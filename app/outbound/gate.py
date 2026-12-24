"""The outbound gate: the only caller of a channel provider (I3, LLD 09 §3.3).

The checks and the send share one transaction that locks the conversation and the contact. A STOP or
a takeover therefore either commits first and blocks the message, or waits until it is marked sent,
and two senders cannot both pass the "only one" rules.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from app.channels.port import (
    ChannelCapabilities,
    ChannelError,
    ChannelProvider,
    OutboundContent,
    TemplateContent,
    TextContent,
)
from app.channels.registry import ChannelRegistry, UnknownChannel
from app.channels.webchat import contact_key
from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import JobKind, Mode, Priority, Source, TimelineType
from app.core.records import MessageRow, NewJob
from app.db.pool import Database
from app.db.repos.messages import MessageRepo
from app.db.repos.outbound import OutboundRepo, SendContext
from app.db.tx import Tx
from app.jobs.queue import JobQueue
from app.outbound.guardrail import Block, Guardrail
from app.recorder.events import MessageCreated
from app.recorder.recorder import Recorder

log = logging.getLogger(__name__)

SEND_TIMEOUT_S = 5.0
RETRY_DELAY = timedelta(seconds=2)
SEND_ATTEMPTS = 6

BlockReason = Literal[
    "opted_out", "human_mode", "reminder_already_sent", "window_closed", "cannot_initiate", "guardrail"
]


@dataclass(frozen=True)
class Sent:
    external_id: str | None
    delivery: str


@dataclass(frozen=True)
class Blocked:
    reason: BlockReason


@dataclass(frozen=True)
class Deferred:
    """A retryable provider error: the message stays queued and a send_message job retries."""

    error: str


@dataclass(frozen=True)
class Failed:
    error: str


SendResult = Sent | Blocked | Deferred | Failed

_SOURCES = {"agent": Source.AGENT, "human": Source.HUMAN, "system": Source.SYSTEM}


def send_job(message_id: str, conversation_id: str, due_at) -> NewJob:
    return NewJob(
        kind=JobKind.SEND_MESSAGE,
        priority=Priority.P0,
        due_at=due_at,
        conversation_id=conversation_id,
        message_id=message_id,
        dedupe_key=f"send:{message_id}",
        max_attempts=SEND_ATTEMPTS,
    )


class OutboundGate:
    def __init__(
        self,
        db: Database,
        registry: ChannelRegistry,
        recorder: Recorder,
        jobs: JobQueue,
        clock: Clock,
        guardrail: Guardrail | None = None,
    ) -> None:
        self._db = db
        self._registry = registry
        self._recorder = recorder
        self._jobs = jobs
        self._clock = clock
        self._guardrail = guardrail or Guardrail()
        self._messages = MessageRepo()
        self._outbound = OutboundRepo()

    def capabilities(self, channel: str) -> ChannelCapabilities:
        """For callers that may not import the registry (TurnContext.caps)."""
        return self._registry.get(channel).capabilities

    async def send(self, message_id: str) -> SendResult:
        """Send one queued outbound message. Safe to call again: a message that is no longer queued
        returns what happened to it. Call it outside a transaction."""
        async with self._db.tx() as tx:
            await self._outbound.lock_message(tx, message_id)
            message = await self._messages.get(tx, message_id)
            if message.direction != "out":
                raise ValueError("not an outbound message")
            if message.delivery != "queued":
                return _already(message)
            context = await self._outbound.context(tx, message.conversation_id, lock=True)
            try:
                provider = self._registry.get(context.channel)
            except UnknownChannel:
                return await self._failed(tx, message, "unknown_channel")
            if reason := await self._refusal(tx, message, context, provider.capabilities):
                return await self._block(tx, message, context, reason)
            return await self._deliver(tx, message, context, provider)

    async def _refusal(
        self, tx: Tx, message: MessageRow, context: SendContext, caps: ChannelCapabilities
    ) -> BlockReason | None:
        stop_confirm = message.kind == "stop_confirm"
        first_confirm = stop_confirm and not await self._messages.stop_confirm_sent_to_contact(
            tx, context.contact_id
        )
        if (stop_confirm or context.opted_out) and not first_confirm:
            return "opted_out"
        if message.author == "agent" and not stop_confirm and context.mode is Mode.HUMAN:
            return "human_mode"
        if message.kind == "reminder" and await self._messages.has_sent_kind(
            tx, context.conversation_id, "reminder"
        ):
            return "reminder_already_sent"
        if not caps.can_initiate and not await self._outbound.anything_exchanged(tx, context.conversation_id):
            return "cannot_initiate"
        if caps.session_window and not (caps.supports_templates and _template_key(message)):
            last = context.last_inbound_at
            if last is None or self._clock.now() - last > caps.session_window:
                return "window_closed"
        # Desk text, and any agent text that did not come from a reviewed template, gets the lexicon.
        reviewed = message.author != "human" and bool(message.content.get("templates"))
        check = self._guardrail.check(
            message.text or "", message.language, reviewed_template=reviewed, max_chars=caps.max_text_chars
        )
        return "guardrail" if isinstance(check, Block) else None

    async def _deliver(
        self, tx: Tx, message: MessageRow, context: SendContext, provider: ChannelProvider
    ) -> SendResult:
        deadline = Deadline.after(self._clock, SEND_TIMEOUT_S)
        content = _content(message, provider.capabilities)
        try:
            receipt = await asyncio.wait_for(
                provider.send(context.ref, content, deadline=deadline), deadline.remaining()
            )
        except (ChannelError, TimeoutError) as error:
            kind = error.kind if isinstance(error, ChannelError) else "unknown"
            log.warning("gate.send_failed", extra={"message_id": message.id, "code": kind})
            if isinstance(error, ChannelError) and not error.retryable:
                return await self._failed(tx, message, kind)
            # no-op while a send job for this message is active: that job retries instead
            await self._jobs.enqueue(
                tx, send_job(message.id, context.conversation_id, self._clock.now() + RETRY_DELAY)
            )
            return Deferred(kind)
        await self._messages.mark_sent(tx, message.id, receipt.external_id, receipt.delivery)
        await provider.on_sent(tx, context.ref, message.id, contact_key=contact_key(context.phone_hash))
        await self._timeline(
            tx, message, context, TimelineType.MESSAGE_OUT, {"message_id": message.id, "kind": message.kind}
        )
        if message.kind == "reminder":
            await self._timeline(tx, message, context, TimelineType.REMINDER_SENT, {"message_id": message.id})
        await self._notify(tx, message)
        return Sent(receipt.external_id, receipt.delivery)

    async def _block(self, tx: Tx, message: MessageRow, context: SendContext, reason: BlockReason) -> Blocked:
        await self._messages.mark_blocked(tx, message.id, reason)
        await self._timeline(
            tx, message, context, TimelineType.MESSAGE_BLOCKED, {"message_id": message.id, "reason": reason}
        )
        await self._notify(tx, message)
        return Blocked(reason)

    async def _failed(self, tx: Tx, message: MessageRow, error: str) -> Failed:
        await self._messages.mark_failed(tx, message.id, error)
        await self._notify(tx, message)
        return Failed(error)

    async def _timeline(
        self,
        tx: Tx,
        message: MessageRow,
        context: SendContext,
        type: TimelineType,
        details: dict[str, str],
    ) -> None:
        await self._recorder.timeline(
            tx,
            tenant_ref=context.tenant_ref,
            awb=context.awb,
            ndr_id=context.ndr_id,
            conversation_id=context.conversation_id,
            type=type,
            source=_SOURCES[message.author],
            details=details,
        )

    async def _notify(self, tx: Tx, message: MessageRow) -> None:
        await self._recorder.notify(
            tx, MessageCreated(conversation_id=message.conversation_id, message_id=message.id)
        )


def _template_key(message: MessageRow) -> str | None:
    keys = message.content.get("templates") or []
    return keys[0] if len(keys) == 1 else None


def _content(message: MessageRow, caps: ChannelCapabilities) -> OutboundContent:
    key = _template_key(message)
    if caps.supports_templates and key and message.language:
        return TemplateContent(
            key, message.language, tuple(message.content.get("params", ())), message.text or ""
        )
    return TextContent(message.text or "")


def _already(message: MessageRow) -> SendResult:
    if message.delivery == "blocked":
        return Blocked(message.block_reason)
    if message.delivery == "failed":
        return Failed(message.delivery_error or "unknown")
    return Sent(message.external_id, message.delivery)
