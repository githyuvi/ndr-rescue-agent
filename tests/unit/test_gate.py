"""The gate's rules over a table of channel capabilities and conversation state (LLD 09 §3.3, §6).

The repositories are faked: what matters here is that the rules come from the capabilities only.
"""

from contextlib import asynccontextmanager
from datetime import timedelta

import pytest

from app.channels.port import ChannelError, SendReceipt, TemplateContent, TextContent
from app.channels.registry import ChannelRegistry
from app.core.channels import ChannelCapabilities
from app.core.enums import Mode
from app.core.records import MessageRow
from app.db.repos.outbound import SendContext
from app.outbound.gate import Blocked, Deferred, Failed, OutboundGate, Sent

HOURS_24 = timedelta(hours=24)


def caps(**change) -> ChannelCapabilities:
    base = dict(
        can_initiate=True,
        session_window=None,
        supports_templates=False,
        delivery_receipts=frozenset(),
        max_text_chars=2000,
        pickup_delivery=False,
    )
    return ChannelCapabilities(**{**base, **change})


WEB = caps()
WHATSAPP_LIKE = caps(session_window=HOURS_24, supports_templates=True)
TELEGRAM_LIKE = caps(can_initiate=False)


class FakeProvider:
    name = "fake"

    def __init__(self, capabilities, error: Exception | None = None) -> None:
        self.capabilities = capabilities
        self.error = error
        self.sent: list = []

    async def send(self, conversation, content, *, deadline):
        if self.error:
            raise self.error
        self.sent.append(content)
        return SendReceipt("ext-1", "sent")

    async def on_sent(self, tx, conversation, message_id, *, contact_key):
        return None


class Fakes:
    """MessageRepo, OutboundRepo, Recorder, JobQueue and Database in one."""

    def __init__(self, clock, message, context, **facts) -> None:
        self.clock, self.message, self.context_row, self.facts = clock, message, context, facts
        self.blocked: str | None = None
        self.failed: str | None = None
        self.jobs: list = []
        self.events: list = []

    @asynccontextmanager
    async def tx(self):
        yield None

    async def lock_message(self, tx, message_id): ...

    async def get(self, tx, message_id):
        return self.message

    async def context(self, tx, conversation_id, *, lock=False):
        assert lock, "the gate must read opt-out and mode under the lock"
        return self.context_row

    async def stop_confirm_sent_to_contact(self, tx, contact_id):
        return self.facts.get("confirmed", False)

    async def has_sent_kind(self, tx, conversation_id, kind):
        return self.facts.get("reminded", False)

    async def anything_exchanged(self, tx, conversation_id):
        return self.facts.get("exchanged", False)

    async def mark_sent(self, tx, message_id, external_id, delivery): ...

    async def mark_blocked(self, tx, message_id, reason):
        self.blocked = reason

    async def mark_failed(self, tx, message_id, error):
        self.failed = error

    async def enqueue(self, tx, job):
        self.jobs.append(job)

    async def timeline(self, tx, **event):
        self.events.append(event["type"].value)

    async def notify(self, tx, event): ...


def message(clock, **change) -> MessageRow:
    base = dict(
        id="m1",
        conversation_id="c1",
        channel="fake",
        direction="out",
        author="agent",
        author_user_id=None,
        kind="reply",
        text="hello",
        content={"templates": ["clarify"], "params": []},
        language="en",
        external_id=None,
        delivery="queued",
        delivery_error=None,
        block_reason=None,
        processed_at=None,
        created_at=clock.now(),
        sent_at=None,
        delivered_at=None,
    )
    return MessageRow(**{**base, **change})


async def run(clock, capabilities, *, msg=None, context=None, error=None, **facts):
    row = message(clock, **(msg or {}))
    where = dict(
        conversation_id="c1",
        tenant_ref="t",
        ndr_id="n",
        awb="A",
        channel="fake",
        mode=Mode.AGENT,
        last_inbound_at=None,
        contact_id="k",
        opted_out=False,
        phone_hash=b"h" * 32,
    )
    fakes = Fakes(clock, row, SendContext(**{**where, **(context or {})}), **facts)
    provider = FakeProvider(capabilities, error)
    gate = OutboundGate(fakes, ChannelRegistry([provider]), fakes, fakes, clock)
    gate._messages = gate._outbound = fakes
    return await gate.send("m1"), fakes, provider


HUMAN = {"mode": Mode.HUMAN}
OUT = {"opted_out": True}
STOP = {"kind": "stop_confirm", "author": "system"}
REMINDER = {"kind": "reminder"}
FREE_TEXT = {"content": {}}


@pytest.mark.parametrize("capabilities", [WEB, WHATSAPP_LIKE, caps(pickup_delivery=True)])
@pytest.mark.parametrize(
    "msg, context, facts, expected",
    [
        ({}, {}, {}, None),
        ({}, OUT, {}, "opted_out"),
        (REMINDER, OUT, {}, "opted_out"),
        ({"author": "human", "kind": "human"}, OUT, {}, "opted_out"),
        (STOP, OUT, {}, None),
        (STOP, {**OUT, **HUMAN}, {}, None),
        (STOP, OUT, {"confirmed": True}, "opted_out"),
        ({}, HUMAN, {}, "human_mode"),
        ({"author": "human", "kind": "human"}, HUMAN, {}, None),
        (REMINDER, {}, {}, None),
        (REMINDER, {}, {"reminded": True}, "reminder_already_sent"),
        ({"author": "human", "text": "10% off"}, {}, {}, "guardrail"),
        ({**FREE_TEXT, "text": "a refund for you", "kind": "opener"}, {}, {}, "guardrail"),
        ({"text": "no discount", "content": {"templates": ["decline_discount"]}}, {}, {}, None),
    ],
)
async def test_rules_that_hold_on_every_channel(clock, capabilities, msg, context, facts, expected):
    context = {**context, "last_inbound_at": clock.now()}
    result, fakes, provider = await run(clock, capabilities, msg=msg, context=context, **facts)
    if expected is None:
        assert isinstance(result, Sent) and len(provider.sent) == 1
    else:
        assert result == Blocked(expected) and fakes.blocked == expected and provider.sent == []
        assert fakes.events == ["MESSAGE_BLOCKED"]


@pytest.mark.parametrize(
    "age, msg, expected",
    [
        (timedelta(hours=23, minutes=59), FREE_TEXT, None),
        (timedelta(hours=24, minutes=1), FREE_TEXT, "window_closed"),
        (None, FREE_TEXT, "window_closed"),
        (timedelta(hours=30), {}, None),  # a template may be sent outside the window
    ],
)
async def test_the_session_window(clock, age, msg, expected):
    context = {"last_inbound_at": clock.now() - age if age else None}
    result, _, provider = await run(clock, WHATSAPP_LIKE, msg=msg, context=context)
    if expected:
        assert result == Blocked(expected)
    else:
        assert isinstance(result, Sent)
        wanted = TextContent if msg else TemplateContent
        assert isinstance(provider.sent[0], wanted)


async def test_a_channel_that_cannot_initiate(clock):
    result, _, _ = await run(clock, TELEGRAM_LIKE, msg={"kind": "opener"})
    assert result == Blocked("cannot_initiate")
    result, _, provider = await run(clock, TELEGRAM_LIKE, exchanged=True)
    assert isinstance(result, Sent) and provider.sent == [TextContent("hello")]


async def test_a_reminder_is_recorded_as_one(clock):
    _, fakes, _ = await run(clock, WEB, msg=REMINDER)
    assert fakes.events == ["MESSAGE_OUT", "REMINDER_SENT"]


@pytest.mark.parametrize("error", [ChannelError("provider_down", retryable=True), TimeoutError()])
async def test_a_retryable_error_keeps_the_message_queued_with_a_job(clock, error):
    result, fakes, _ = await run(clock, WEB, error=error)
    assert isinstance(result, Deferred) and fakes.failed is None
    assert [(j.kind.value, j.dedupe_key, j.max_attempts) for j in fakes.jobs] == [
        ("send_message", "send:m1", 6)
    ]


async def test_a_final_error_fails_the_message(clock):
    error = ChannelError("recipient_unreachable", retryable=False)
    result, fakes, _ = await run(clock, WEB, error=error)
    assert result == Failed("recipient_unreachable") and fakes.failed == "recipient_unreachable"
    assert fakes.jobs == []


async def test_a_message_that_is_no_longer_queued_is_not_sent_again(clock):
    for delivery, expected in (
        ("sent", Sent(None, "sent")),
        ("failed", Failed("unknown")),
    ):
        result, _, provider = await run(clock, WEB, msg={"delivery": delivery})
        assert result == expected and provider.sent == []
    result, _, _ = await run(clock, WEB, msg={"delivery": "blocked", "block_reason": "opted_out"})
    assert result == Blocked("opted_out")
