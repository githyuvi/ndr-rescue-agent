"""The gate, the inbound router and brand config against PostgreSQL (LLD 09 §3, §6; 07 §3.4)."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime

import pytest

from app.channels.eval import EvalProvider
from app.channels.inbound import ClientMessageIdReused, InboundRouter
from app.channels.port import ChannelError, InboundMessage, SendReceipt
from app.channels.registry import ChannelRegistry, build_registry
from app.channels.webchat import CAPABILITIES, WebChatProvider, contact_key
from app.config import Settings
from app.core.clock import SystemClock
from app.core.enums import JobKind, Language, Mode
from app.core.ids import new_ulid
from app.core.replies import ReplySpec, TemplateRef
from app.db.errors import NotFound
from app.db.repos.messages import MessageRepo
from app.domain.brands import DEMO_OPS_CONTACT, SEEDED_BRANDS, BrandService, InvalidBrandPatch, seed_brands
from app.jobs.handlers import register_send_handler, stale_send_sweep
from app.jobs.queue import JobQueue
from app.jobs.runner import JobRunner
from app.outbound.composer import ComposeContext, ReplyComposer
from app.outbound.gate import Blocked, Deferred, OutboundGate, Sent

from .test_data_layer import CONTACTS, ROOT, outbound, recorder, seed_conversation

MESSAGES = MessageRepo()
CLOCK = SystemClock()
CTX = ComposeContext(brand="BrandA", item="Shirt", ops_contact=DEMO_OPS_CONTACT)


class Stack:
    def __init__(self, db, provider=None, **settings) -> None:
        self.db = db
        self.recorder = recorder(**settings)
        self.queue = JobQueue(db, self.recorder)
        registry = (
            ChannelRegistry([provider, EvalProvider()])
            if provider
            else build_registry(Settings(_env_file=None, eval_hooks_enabled=True), self.recorder)
        )
        self.gate = OutboundGate(db, registry, self.recorder, self.queue, CLOCK)
        self.router = InboundRouter(db, self.recorder, self.queue, CLOCK, CONTACTS)

    async def queue_message(self, conversation_id, key="ask_slot", kind="reply", **values) -> str:
        composed = ReplyComposer().compose(
            ReplySpec((TemplateRef(key, values),)), language=Language.EN, tone="neutral", ctx=CTX
        )
        async with self.db.tx() as tx:
            row = composed.outbound(
                message_id=new_ulid(), conversation_id=conversation_id, channel="webchat", kind=kind
            )
            await MESSAGES.insert_outbound(tx, row)
        return row.id

    async def say(self, conversation_id, text, client_id=None, channel="webchat") -> str:
        return await self.router.accept(
            InboundMessage(channel, conversation_id, client_id or new_ulid(), text, datetime.now(UTC))
        )

    async def fetch(self, sql, *args):
        async with self.db.tx() as tx:
            return await tx.fetch(sql, *args)

    async def events(self) -> list[str]:
        return [r["type"] for r in await self.fetch("SELECT type FROM timeline_event ORDER BY id")]

    async def visible(self, conversation_id) -> list[str]:
        async with self.db.tx() as tx:
            return [m.id for m in await MESSAGES.list_visible(tx, conversation_id)]

    async def take_over(self, conversation_id) -> None:
        async with self.db.tx() as tx:
            await tx.execute("UPDATE conversation SET mode = $2 WHERE id = $1", conversation_id, Mode.HUMAN)


class Listener:
    def __init__(self, db, channel) -> None:
        self.db, self.channel, self.payloads = db, channel, []

    async def __aenter__(self):
        self.connection = await self.db.connect_dedicated()
        await self.connection.add_listener(self.channel, lambda *a: self.payloads.append(a[3]))
        return self

    async def __aexit__(self, *_):
        await self.connection.close()


class SlowProvider(WebChatProvider):
    """Holds a send until the test lets it go."""

    def __init__(self) -> None:
        super().__init__(recorder())
        self.entered, self.go = asyncio.Event(), asyncio.Event()

    async def send(self, conversation, content, *, deadline):
        self.entered.set()
        await self.go.wait()
        return await super().send(conversation, content, deadline=deadline)


async def test_opt_out_and_takeover_are_read_fresh_at_send_time(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    composed_before = await stack.queue_message(conv.id)
    await stack.take_over(conv.id)
    assert await stack.gate.send(composed_before) == Blocked("human_mode")

    async with db.tx() as tx:
        await tx.execute("UPDATE conversation SET mode = 'agent' WHERE id = $1", conv.id)
    reply = await stack.queue_message(conv.id)
    await stack.say(conv.id, "STOP")  # arrives between compose and send (D6)
    assert await stack.gate.send(reply) == Blocked("opted_out")
    assert [m for m in await stack.visible(conv.id) if m in (reply, composed_before)] == []
    assert (await stack.events()).count("MESSAGE_BLOCKED") == 2


@pytest.mark.parametrize("mode", [Mode.AGENT, Mode.HUMAN])
async def test_exactly_one_stop_confirmation(db, mode):
    stack = Stack(db)
    conv = await seed_conversation(db)
    await stack.say(conv.id, "stop.")
    if mode is Mode.HUMAN:  # SD-32
        await stack.take_over(conv.id)
    first, second = [await stack.queue_message(conv.id, "stop_confirm", "stop_confirm") for _ in range(2)]
    results = await asyncio.gather(*(stack.gate.send(m) for m in (first, second, first)))
    assert sum(isinstance(r, Sent) for r in (results[0], results[1])) == 1
    assert Blocked("opted_out") in results
    third = await stack.queue_message(conv.id, "stop_confirm", "stop_confirm")
    assert await stack.gate.send(third) == Blocked("opted_out")


async def test_exactly_one_reminder(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    ids = [await stack.queue_message(conv.id, "reminder", "reminder") for _ in range(2)]
    results = await asyncio.gather(*(stack.gate.send(m) for m in ids))
    assert sorted(type(r).__name__ for r in results) == ["Blocked", "Sent"]
    assert Blocked("reminder_already_sent") in results
    assert (await stack.events()).count("REMINDER_SENT") == 1


async def test_a_stop_waits_for_a_send_in_progress_and_then_blocks_everything(db):
    provider = SlowProvider()
    stack = Stack(db, provider)
    conv = await seed_conversation(db)
    reply, later = [await stack.queue_message(conv.id) for _ in range(2)]
    sending = asyncio.create_task(stack.gate.send(reply))
    await asyncio.wait_for(provider.entered.wait(), 5)
    stopping = asyncio.create_task(stack.say(conv.id, "STOP"))
    await asyncio.sleep(0.3)
    assert not stopping.done()  # the STOP cannot commit in the middle of a send
    provider.go.set()
    assert isinstance(await sending, Sent)
    await stopping
    assert await stack.gate.send(later) == Blocked("opted_out")


async def test_a_double_submit_creates_one_message(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    client_id = new_ulid()
    ids = await asyncio.gather(*(stack.say(conv.id, "parso subah", client_id) for _ in range(5)))
    assert len(set(ids)) == 1
    assert [r["id"] for r in await stack.fetch("SELECT id FROM message")] == [ids[0]]
    jobs = await stack.fetch("SELECT kind, message_id, dedupe_key, priority FROM job")
    assert [tuple(j) for j in jobs] == [("process_inbound", ids[0], f"inbound:{ids[0]}", 0)]
    assert await stack.events() == ["MESSAGE_IN"]
    row = (await stack.fetch("SELECT last_inbound_at, last_message_at FROM conversation"))[0]
    assert row["last_inbound_at"] and row["last_message_at"]
    assert not (await stack.fetch("SELECT opted_out FROM customer_contact"))[0][0]


async def test_inbound_is_refused_for_the_wrong_thread_or_channel(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    with pytest.raises(NotFound):
        await stack.say("nope", "hi")
    with pytest.raises(NotFound):
        await stack.say(conv.id, "hi", channel="eval")
    async with db.tx() as tx:
        await tx.execute(
            "INSERT INTO message (id, channel, direction, author, kind, external_id, delivery) "
            "VALUES ('x', 'webchat', 'in', 'customer', 'inbound', 'taken', 'received')"
        )
    with pytest.raises(ClientMessageIdReused):
        await stack.say(conv.id, "hi", "taken")


async def test_web_chat_send_notifies_and_receipts_move_forward(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    opener = await stack.queue_message(conv.id, "opener.ADDRESS_ISSUE", "opener")
    assert await stack.visible(conv.id) == []  # queued is never shown
    async with Listener(db, "chat_events") as chat:
        assert await stack.gate.send(opener) == Sent(None, "sent")
        await asyncio.sleep(0.2)
    async with db.tx() as tx:
        phone_hash = await tx.fetchval("SELECT phone_hash FROM customer_contact")
    assert [json.loads(p) for p in chat.payloads] == [
        {"contact_key": contact_key(phone_hash), "conversation_id": conv.id, "message_id": opener}
    ]
    assert await stack.visible(conv.id) == [opener]

    async def first_contact():
        return (await stack.fetch("SELECT first_contact_at FROM conversation"))[0][0]

    assert await first_contact() is None
    at = datetime(2026, 12, 24, 7, 0, tzinfo=UTC)
    await stack.router.mark_delivered(conv.id, [opener], at)
    await stack.router.mark_delivered(conv.id, [opener], datetime.now(UTC))
    assert await first_contact() == at
    await stack.router.mark_read(conv.id, opener, datetime.now(UTC))
    assert (await stack.fetch("SELECT delivery FROM message"))[0][0] == "read"
    assert await stack.events() == ["MESSAGE_OUT", "MESSAGE_DELIVERY", "MESSAGE_DELIVERY"]


async def test_eval_replies_are_picked_up_in_order_and_no_job_is_made(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        await tx.execute("UPDATE conversation SET channel = 'eval'")
    assert stack.gate.capabilities("eval").pickup_delivery
    assert stack.gate.capabilities("webchat") == CAPABILITIES
    ids = [await stack.queue_message(conv.id, "reminder", "reminder"), await stack.queue_message(conv.id)]
    for message_id in ids:
        assert await stack.gate.send(message_id) == Sent(None, "awaiting_pickup")
    await stack.say(conv.id, "hello", channel="eval")
    assert await stack.fetch("SELECT 1 FROM job") == []
    assert [m.id for m in await stack.router.take_pickup(conv.id)] == ids
    assert await stack.router.take_pickup(conv.id) == []
    assert (await stack.fetch("SELECT first_contact_at FROM conversation"))[0][0] is None  # no opener here


class Flaky(WebChatProvider):
    def __init__(self, failures: int) -> None:
        super().__init__(recorder())
        self.failures = failures

    async def send(self, conversation, content, *, deadline) -> SendReceipt:
        if self.failures:
            self.failures -= 1
            raise ChannelError("provider_down", retryable=True)
        return await super().send(conversation, content, deadline=deadline)


async def test_a_retryable_send_error_is_retried_by_the_send_job(db):
    stack = Stack(db, Flaky(failures=2))
    conv = await seed_conversation(db)
    message_id = await stack.queue_message(conv.id)
    assert await stack.gate.send(message_id) == Deferred("provider_down")
    handlers = {}
    register_send_handler(handlers, gate=stack.gate)
    runner = JobRunner(stack.queue, handlers)

    async def due_now():
        async with db.tx() as tx:
            await tx.execute("UPDATE job SET due_at = now()")

    await due_now()
    assert await runner.run_one()  # fails again: the job stays, with a backoff
    job = (await stack.fetch("SELECT status, attempts, last_error FROM job"))[0]
    assert tuple(job) == ("queued", 1, "SendDeferred")
    await due_now()
    assert await runner.run_one()
    assert await stack.visible(conv.id) == [message_id]
    assert [r["status"] for r in await stack.fetch("SELECT status FROM job")] == ["done"]


async def test_the_sweep_gives_a_forgotten_message_a_job(db):
    stack = Stack(db)
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        old = await MESSAGES.insert_outbound(tx, outbound(conv.id))
        await tx.execute("UPDATE message SET created_at = now() - interval '2 minutes'")
        await MESSAGES.insert_outbound(tx, outbound(conv.id))  # fresh: left alone
    sweep = stale_send_sweep(db, stack.queue, CLOCK)
    await sweep()
    await sweep()
    jobs = await stack.fetch("SELECT kind, message_id FROM job")
    assert [tuple(j) for j in jobs] == [(JobKind.SEND_MESSAGE, old.id)]


async def test_brand_config_seed_cache_and_update(db):
    service = BrandService(db, recorder(), CLOCK)
    other = BrandService(db, recorder(), CLOCK)
    assert await seed_brands(db) == len(SEEDED_BRANDS) + 1
    assert await seed_brands(db) == 0
    plum = await service.get("Plum")
    assert (plum.tone, plum.ops_contact, len(plum.languages)) == ("neutral", DEMO_OPS_CONTACT, 4)
    assert plum.allowed_actions == {"reattempt", "address", "prepaid"}
    assert (await service.get("Never Heard Of")).brand == "Never Heard Of"

    connection = await db.connect_dedicated()
    try:
        await other.listen(connection)
        assert (await other.get("Plum")).tone == "neutral"
        await service.update("Plum", {"tone": "warm", "languages": ["ta", "en"]}, "lead")
        await asyncio.sleep(0.3)
        changed = await other.get("Plum")
    finally:
        await connection.close()
    assert (changed.tone, changed.languages) == ("warm", (Language.TA, Language.EN))
    assert await seed_brands(db) == 0 and (await service.get("Plum")).tone == "warm"

    for patch in ({"languages": []}, {"tone": "rude"}, {"ops_contact": "x"}, {"allowed_actions": ["rto"]}):
        with pytest.raises(InvalidBrandPatch) as error:
            await service.update("Plum", patch, "lead")
        assert set(error.value.fields) == set(patch)


def test_cli_seed_brands(migrated_url):
    env = {"DATABASE_URL": migrated_url, "PATH": "/usr/bin:/bin", "NDR_ENV_FILE": "/nonexistent"}
    for expected in (f"brands: added {len(SEEDED_BRANDS) + 1}", "brands: up to date"):
        done = subprocess.run(
            [sys.executable, "-m", "app.cli", "seed-brands"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert done.stdout.strip() == expected, done.stderr
