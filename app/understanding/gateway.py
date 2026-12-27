"""The LLM gateway (LLD 06 §3.5): two tasks, a schema for each, one retry, every call recorded.

It takes only MaskedText (I2) and returns validated data or a GatewayError, never free text (I7).
"""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.config import Settings
from app.core.clock import Clock, today_ist
from app.core.deadline import Deadline
from app.core.enums import AlertKind, ReasonReading, Source, TimelineType
from app.core.records import ConversationRef
from app.db.pool import Database
from app.llm.client import LlmProvider
from app.llm.prompts.base import Prompt
from app.llm.registry import build_provider
from app.llm.types import ProviderError, ProviderResult
from app.recorder.recorder import Recorder
from app.understanding.schema import (
    REASON_WIRE_SCHEMA,
    WIRE_SCHEMA,
    GatewayError,
    ReasonAnswer,
    ReasonInput,
    Understanding,
    UnderstandInput,
)

__all__ = ["LlmGateway", "LlmProvider", "build_provider"]

log = logging.getLogger(__name__)

_GATEWAY_KIND = {
    "timeout": "timeout",
    "transient": "transient",
    "refused": "refused",
    "truncated": "invalid_output",
    "empty": "invalid_output",
    "misconfigured": "misconfigured",
}
_REASON_TEXT_LIMIT = 200  # characters of the reason code and of the remark


@dataclass(frozen=True)
class _Task[T]:
    """What differs between the questions the model is asked."""

    prompt: Prompt
    schema: dict[str, Any]
    read: Callable[[Any], T]  # validates the parsed answer; raises ValueError
    event: TimelineType  # recorded for a valid answer, with ``details``
    details: Callable[[T], dict[str, Any]]


def _code(value: str) -> str:
    """A provider-supplied name made safe for the recorder, which refuses anything but short codes."""
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "_-:.") else "_" for c in value)
    return safe[:64] or "unknown"


def _json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class LlmGateway:
    def __init__(
        self, provider: LlmProvider, recorder: Recorder, db: Database, clock: Clock, settings: Settings
    ) -> None:
        self._provider = provider
        self._recorder = recorder
        self._db = db
        self._clock = clock
        self._settings = settings
        self._understand = _Task(
            prompt=provider.spec.prompt,
            schema=WIRE_SCHEMA,
            read=Understanding.from_wire,
            event=TimelineType.INTENT,
            details=lambda u: {
                "intent": u.intent.value,
                "language": u.language.value,
                "confidence": u.confidence,
            },
        )
        self._read_reason = _Task(
            prompt=provider.spec.reason_prompt,
            schema=REASON_WIRE_SCHEMA,
            read=ReasonAnswer.from_wire,
            event=TimelineType.REASON_READ,
            details=lambda a: {"reading": a.reading.value, "confidence": a.confidence},
        )

    def _user_message(self, inp: UnderstandInput) -> str:
        today = today_ist(self._clock)
        payload = {
            "today": f"{today.isoformat()} {today:%a}",  # to complete a date such as "on the 26th"
            "flow": inp.flow,
            "state": inp.state,
            "expecting": list(inp.expecting),
            "language_hint": inp.language_hint,
            "recent_turns": [{"role": role, "text": str(text)} for role, text in inp.recent_turns],
            "message": str(inp.message),
        }
        return _json(payload)

    async def understand(
        self, inp: UnderstandInput, *, conversation: ConversationRef, deadline: Deadline
    ) -> Understanding | GatewayError:
        """Raises only for our own faults (database down, say), never for the model's."""
        return await self._ask(self._understand, self._user_message(inp), conversation, deadline)

    async def read_reason(
        self, inp: ReasonInput, *, conversation: ConversationRef, deadline: Deadline
    ) -> ReasonReading | GatewayError:
        """What an unfamiliar reason code and its courier remark mean (SD-58). Raises as ``understand``."""
        # Cut here, after masking: a phone number cut in half would no longer be recognised as one.
        remark = str(inp.remark)[:_REASON_TEXT_LIMIT] if inp.remark is not None else ""
        payload = {
            "reason_code": str(inp.code)[:_REASON_TEXT_LIMIT],
            "courier_remark": remark.strip() or None,
        }
        answer = await self._ask(self._read_reason, _json(payload), conversation, deadline)
        return answer if isinstance(answer, GatewayError) else answer.reading

    async def _ask[T](
        self, task: _Task[T], user: str, conversation: ConversationRef, deadline: Deadline
    ) -> T | GatewayError:
        failure = "transient"
        retry = self._provider.spec.retry
        for attempt in range(1, retry.attempts + 1):
            if not deadline.fits(retry.min_budget_s):
                return GatewayError(kind="deadline")
            result, error, answer, wait_s = await self._attempt(
                task, user, deadline.cap(retry.call_timeout_s)
            )
            await self._record(task, conversation, attempt, result, error, answer)
            if answer is not None:
                return answer
            failure = _GATEWAY_KIND.get(error, "invalid_output")
            if not retry.should_retry(error):
                break
            if wait_s and attempt < retry.attempts and deadline.fits(wait_s + retry.min_budget_s):
                # A 429 that says when to come back. Real time: the provider counts real seconds.
                # When the wait does not fit the deadline, the retry is immediate, as for any error.
                await asyncio.sleep(wait_s)
        return GatewayError(kind=failure)

    async def _attempt[T](
        self, task: _Task[T], user: str, timeout_s: float
    ) -> tuple[ProviderResult | None, str | None, T | None, float | None]:
        """(what was billed, error code, the validated answer, seconds the provider asked us to wait)."""
        try:
            # The SDK timeouts apply per read; this one bounds the whole call.
            async with asyncio.timeout(timeout_s):
                result = await self._provider.complete_json(
                    system=task.prompt.system, user=user, schema=task.schema, timeout_s=timeout_s
                )
        except TimeoutError:
            return None, "timeout", None, None
        except ProviderError as exc:
            return exc.usage, exc.kind, None, exc.retry_after_s
        try:
            return result, None, task.read(json.loads(result.text)), None
        except (ValueError, RecursionError):  # the message could quote the output: it is not logged
            return result, "invalid_output", None, None

    async def _record[T](
        self,
        task: _Task[T],
        conversation: ConversationRef,
        attempt: int,
        result: ProviderResult | None,
        error: str | None,
        answer: T | None,
    ) -> None:
        provider = self._provider.name
        model = _code(result.model if result else self._provider.model)
        latency_ms = result.latency_ms if result else None
        log.info(
            "llm.call",
            extra={
                "conversation_id": conversation.conversation_id,
                "attempt": attempt,
                "code": error or "ok",
                "latency_ms": latency_ms,
                "request_id": result.request_id if result else None,
            },
        )
        timeline = {
            "tenant_ref": conversation.tenant_ref,
            "awb": conversation.awb,
            "ndr_id": conversation.ndr_id,
            "conversation_id": conversation.conversation_id,
            "source": Source.AGENT,
        }
        async with self._db.tx() as tx:
            if result is not None:  # no usage, no cost row: what a lost call cost is unknown
                await self._recorder.cost(
                    tx,
                    conversation_id=conversation.conversation_id,
                    units={
                        "provider": provider,
                        "model": model,
                        "input": result.input_tokens,
                        "output": result.output_tokens,
                        "cache_hit": result.cache_read_tokens,
                    },
                    cost=self._provider.spec.pricing.cost(result.usage),
                    latency_ms=latency_ms,
                )
            details = {
                "attempt": attempt,
                "ok": error is None,
                "provider": provider,
                "model": model,
                "prompt": task.prompt.version,
                "latency_ms": latency_ms,
            }
            if error:
                details["code"] = error
            await self._recorder.timeline(tx, type=TimelineType.LLM_CALL, details=details, **timeline)
            if answer is not None:
                await self._recorder.timeline(tx, type=task.event, details=task.details(answer), **timeline)
                await self._recorder.clear_alert(tx, AlertKind.LLM_MISCONFIGURED)
            elif error == "misconfigured":
                await self._recorder.raise_alert(tx, AlertKind.LLM_MISCONFIGURED, {"provider": provider})
