"""The LLM gateway (HLD §4.8, LLD 06 §3.5): one task, one schema, one retry, every call recorded.

It takes only MaskedText (I2) and returns validated data or a GatewayError, never free text (I7).
"""

import asyncio
import json
import logging
from pathlib import Path

from app.config import Settings
from app.core.clock import Clock, today_ist
from app.core.deadline import Deadline
from app.core.enums import AlertKind, Source, TimelineType
from app.core.errors import ConfigError
from app.core.records import ConversationRef
from app.db.pool import Database
from app.recorder.recorder import Recorder
from app.understanding.providers import LlmProvider, ProviderError, ProviderResult, build_provider
from app.understanding.schema import WIRE_SCHEMA, GatewayError, Understanding, UnderstandInput

__all__ = ["PROMPT_VERSION", "SYSTEM_PROMPT", "LlmGateway", "LlmProvider", "build_provider"]

log = logging.getLogger(__name__)

PROMPT_VERSION = "understand_v1"
ATTEMPTS = 2  # one retry
MIN_BUDGET_S = 1.0  # no call is started with less than this left
CALL_TIMEOUT_S = 8.0

_GATEWAY_KIND = {
    "timeout": "timeout",
    "transient": "transient",
    "refused": "refused",
    "truncated": "invalid_output",
    "empty": "invalid_output",
    "misconfigured": "misconfigured",
}


def _load_prompt() -> str:
    path = Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"prompt file {path.name} is missing") from None


# Frozen: no dates, ids or per-conversation data, so that the providers can cache the prefix.
SYSTEM_PROMPT = _load_prompt()


def _code(value: str) -> str:
    """A provider-supplied name made safe for the recorder, which refuses anything but short codes."""
    safe = "".join(c if c.isascii() and (c.isalnum() or c in "_-:.") else "_" for c in value)
    return safe[:64] or "unknown"


class LlmGateway:
    def __init__(
        self, provider: LlmProvider, recorder: Recorder, db: Database, clock: Clock, settings: Settings
    ) -> None:
        self._provider = provider
        self._recorder = recorder
        self._db = db
        self._clock = clock
        self._settings = settings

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
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    async def understand(
        self, inp: UnderstandInput, *, conversation: ConversationRef, deadline: Deadline
    ) -> Understanding | GatewayError:
        """Raises only for our own faults (database down, say), never for the model's."""
        user = self._user_message(inp)
        failure = "transient"
        for attempt in range(1, ATTEMPTS + 1):
            if not deadline.fits(MIN_BUDGET_S):
                return GatewayError(kind="deadline")
            result, error, understanding = await self._attempt(user, deadline.cap(CALL_TIMEOUT_S))
            await self._record(conversation, attempt, result, error, understanding)
            if understanding is not None:
                return understanding
            failure = _GATEWAY_KIND.get(error, "invalid_output")
            if error == "misconfigured":
                break
        return GatewayError(kind=failure)

    async def _attempt(
        self, user: str, timeout_s: float
    ) -> tuple[ProviderResult | None, str | None, Understanding | None]:
        """(what was billed, error code, the understanding)."""
        try:
            # The SDK timeouts apply per read; this one bounds the whole call.
            async with asyncio.timeout(timeout_s):
                result = await self._provider.complete_json(
                    system=SYSTEM_PROMPT, user=user, schema=WIRE_SCHEMA, timeout_s=timeout_s
                )
        except TimeoutError:
            return None, "timeout", None
        except ProviderError as exc:
            return exc.usage, exc.kind, None
        try:
            return result, None, Understanding.from_wire(json.loads(result.text))
        except (ValueError, RecursionError):  # the message could quote the output: it is not logged
            return result, "invalid_output", None

    async def _record(
        self,
        conversation: ConversationRef,
        attempt: int,
        result: ProviderResult | None,
        error: str | None,
        understanding: Understanding | None,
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
                    latency_ms=latency_ms,
                )
            details = {
                "attempt": attempt,
                "ok": error is None,
                "provider": provider,
                "model": model,
                "prompt": PROMPT_VERSION,
                "latency_ms": latency_ms,
            }
            if error:
                details["code"] = error
            await self._recorder.timeline(tx, type=TimelineType.LLM_CALL, details=details, **timeline)
            if understanding is not None:
                await self._recorder.timeline(
                    tx,
                    type=TimelineType.INTENT,
                    details={
                        "intent": understanding.intent.value,
                        "language": understanding.language.value,
                        "confidence": understanding.confidence,
                    },
                    **timeline,
                )
                await self._recorder.clear_alert(tx, AlertKind.LLM_MISCONFIGURED)
            elif error == "misconfigured":
                await self._recorder.raise_alert(tx, AlertKind.LLM_MISCONFIGURED, {"provider": provider})
