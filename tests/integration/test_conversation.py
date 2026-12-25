"""The engine and the eval hooks on PostgreSQL, against the fake TMS over real HTTP and a scripted model."""
# ruff: noqa: F401, F811  (fixtures are imported by name from virtual_time)

import asyncio
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr

from app.channels.inbound import InboundRouter
from app.channels.port import InboundMessage
from app.config import Settings
from app.core.clock import IST
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import ChannelName, Flow, JobKind, Mode, Outcome, State, WriteStatus
from app.core.ids import new_ulid, tenant_ref_for
from app.core.records import NewConversation, NewNdr, Sealed
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.history import TimelineRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.domain.brands import seed_brands
from app.jobs.handlers import register_conversation_handlers, register_write_handlers
from app.jobs.maintenance import Maintenance
from app.jobs.queue import JobQueue
from app.jobs.runner import JobRunner
from app.llm.registry import DEEPSEEK_FLASH
from app.llm.types import ProviderResult
from app.recorder.recorder import Recorder
from app.tms.client import make_http_client
from app.web import build
from app.writeback import reads

from .fake_tms import FakeTms
from .virtual_time import clock, db

OWN = "fake-own-key-for-tests"
GRADER = "fake-grader-key-for-tests"
KEY = "A" * 43 + "="
CRYPTO = Crypto(SecretStr(KEY))


def wire(intent: str, **over) -> dict:
    return {
        "language": "en",
        "intent": intent,
        "day_kind": "none",
        "offset_days": None,
        "weekday": None,
        "cal_day": None,
        "cal_month": None,
        "slot": None,
        "clock_time": None,
        "refusal_reason": None,
        "confidence": 0.95,
    } | over


ANSWERS = {
    "day after tomorrow morning": wire("schedule", day_kind="relative", offset_days=2, slot="morning"),
    "tomorrow morning": wire("schedule", day_kind="relative", offset_days=1, slot="morning"),
    "tomorrow evening": wire("schedule", day_kind="relative", offset_days=1, slot="evening"),
    "switch me to online": wire("accept_prepaid"),
    "never ordered": wire("not_ordered"),
}


def bookable_day(days_ahead: int) -> str:
    """"tomorrow" or "day after tomorrow", for tests on the real clock. Re-attempts cannot fall on a
    Sunday, so when the day asked for is one, this names the other."""
    if (datetime.now(IST) + timedelta(days=days_ahead)).weekday() == 6:
        days_ahead = 3 - days_ahead
    return "tomorrow" if days_ahead == 1 else "day after tomorrow"


class ScriptedProvider:
    """Answers by a phrase of the message. ``during`` runs once, in the middle of a turn."""
    spec = DEEPSEEK_FLASH

    name = "scripted"
    model = "scripted-1"

    def __init__(self) -> None:
        self.during = None
        self.pause = 0.0
        self.seen: list[str] = []

    async def complete_json(self, *, system, user, schema, timeout_s) -> ProviderResult:
        message = json.loads(user)["message"]
        self.seen.append(message)
        if self.during:
            hook, self.during = self.during, None
            await hook()
        await asyncio.sleep(self.pause)
        answer = next((v for k, v in ANSWERS.items() if k in message.lower()), wire("unclear"))
        return ProviderResult(json.dumps(answer), self.model, 10, 5, 0, 1, None)


@pytest.fixture
async def world(db, clock):
    fake = FakeTms(clock)
    await fake.start()
    fake.add_tenant(OWN, shipments=0)
    fake.add_tenant(GRADER, shipments=0)
    await seed_brands(db)
    settings = Settings(
        tms_api_key=SecretStr(OWN),
        tms_base_url=fake.url,
        pii_encryption_key=SecretStr(KEY),
        eval_hooks_enabled=True,
        _env_file=None,
    )
    provider = ScriptedProvider()
    async with make_http_client(fake.url) as tms_http:
        web = build(settings, db, tms_http, clock, provider)
        transport = httpx.ASGITransport(app=web.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            yield World(db, clock, fake, web, http, provider, settings)
    await fake.stop()


class World:
    def __init__(self, db, clock, fake, web, http, provider, settings) -> None:
        self.db, self.clock, self.fake, self.web = db, clock, fake, web
        self.http, self.provider, self.turns = http, provider, web.turns
        recorder = Recorder()
        self.queue = JobQueue(db, recorder)
        self.writeback = web.turns._writeback
        self.inbound = InboundRouter(db, recorder, self.queue, clock, ContactRepo(CRYPTO))
        handlers = {}
        register_conversation_handlers(handlers, turns=web.turns, clock=clock)
        register_write_handlers(handlers, db=db, writeback=self.writeback, listener=web.turns)
        self.runner = JobRunner(self.queue, handlers)
        self.maintenance = Maintenance(db, recorder, self.writeback)

    def ndr(self, awb: str, reason: str = "CUSTOMER_NOT_REACHABLE", *, key: str = GRADER, **customer):
        return self.fake.tenants[key].add(awb, self.fake._now(), reason, **customer)

    def shipment(self, awb: str, key: str = GRADER) -> dict:
        return self.fake.tenants[key].shipments[awb]

    async def post(self, path: str, body: dict) -> httpx.Response:
        return await self.http.post(f"/api/eval/conversations{path}", json=body)

    async def start(self, awb: str) -> tuple[str, list[str]]:
        response = await self.post("", {"awb": awb, "tms_api_key": GRADER})
        assert response.status_code == 201, response.text
        return response.json()["conversation_id"], [m["text"] for m in response.json()["messages"]]

    async def say(self, cid: str, text: str) -> list[str]:
        response = await self.post(f"/{cid}/messages", {"text": text})
        assert response.status_code == 200, response.text
        assert all(set(m) == {"text"} for m in response.json()["messages"])
        return [m["text"] for m in response.json()["messages"]]

    async def conversation(self, cid: str):
        async with self.db.tx() as tx:
            return await ConversationRepo().get(tx, cid)

    async def messages(self, cid: str) -> list:
        async with self.db.tx() as tx:
            return await MessageRepo().list_for_conversation(tx, cid)

    async def events(self, cid: str) -> list[str]:
        async with self.db.tx() as tx:
            return [e.type for e in await TimelineRepo().list_for_conversation(tx, cid)]

    async def writes(self, cid: str) -> list:
        async with self.db.tx() as tx:
            return await reads.list_writes(tx, cid)

    async def drain(self) -> None:
        while await self.runner.run_one():
            pass

    async def webchat(self, awb: str) -> str:
        """A conversation of our own tenant, opened as ingestion will do it."""
        item = self.ndr(awb, key=OWN)
        tenant = tenant_ref_for(SecretStr(OWN))
        async with self.db.tx() as tx:
            contact = await ContactRepo(CRYPTO).upsert(tx, tenant, "9000000001", "Demo", None)
            await ShipmentRepo().ensure(tx, tenant, awb)
            await NdrRepo().upsert(
                tx,
                NewNdr(
                    tenant_ref=tenant,
                    ndr_id=item["ndr_id"],
                    ndr_seq=1,
                    awb=awb,
                    brand="Plum",
                    reason_code=item["reason_code"],
                    attempt_no=1,
                    attempted_at=self.clock.now(),
                    payment_mode="COD",
                    contact_id=contact.id,
                    address=Sealed(blob=CRYPTO.seal(json.dumps(item["address"]))),
                    items=item["items"],
                    first_contact_deadline=self.clock.now(),
                    is_new=True,
                ),
            )
            conv = await ConversationRepo().insert(
                tx,
                NewConversation(
                    id=new_ulid(),
                    tenant_ref=tenant,
                    ndr_id=item["ndr_id"],
                    channel=ChannelName("webchat"),
                    flow=Flow.RESCHEDULE,
                ),
            )
        await self.turns.start(conv.id, deadline=Deadline.after(self.clock, 30))
        return conv.id

    async def chat(self, cid: str, text: str) -> str:
        return await self.inbound.accept(
            InboundMessage(ChannelName("webchat"), cid, new_ulid(), text, self.clock.now())
        )


# --------------------------------------------------------------------------- each reason code, to the TMS


@pytest.mark.parametrize(
    ("reason", "turns", "outcome", "check"),
    [
        (
            "CUSTOMER_NOT_REACHABLE",
            ["day after tomorrow morning", "yes"],
            Outcome.RESCUED_REATTEMPT,
            lambda s: s["next_attempt"] == {"date": "2026-12-26", "slot": "morning"},
        ),
        (
            "FUTURE_DELIVERY_REQUESTED",
            ["tomorrow evening please", "yes"],
            Outcome.RESCUED_REATTEMPT,
            lambda s: s["next_attempt"] == {"date": "2026-12-25", "slot": "evening"},
        ),
        (
            "ADDRESS_ISSUE",
            ["flat 2, Green Lane, near City Mall, pincode 411045", "yes"],
            Outcome.RESCUED_ADDRESS,
            lambda s: s["address"]["pincode"] == "411045" and s["address"]["landmark"] == "City Mall",
        ),
        (
            "COD_NOT_READY",
            ["ok switch me to online", "yes"],
            Outcome.RESCUED_PREPAID,
            lambda s: s["payment_mode"] == "PREPAID_PENDING",
        ),
        (
            "CUSTOMER_REFUSED",
            ["I never ordered this. Cancel it.", "yes"],
            Outcome.RTO,
            lambda s: s["status"] == "RTO_CONFIRMED",
        ),
    ],
)
async def test_each_reason_from_opener_to_the_tms(world, reason, turns, outcome, check) -> None:
    world.ndr("AWB1", reason)
    cid, opener = await world.start("AWB1")
    assert len(opener) == 1 and "Kurta" in opener[0]
    confirm = await world.say(cid, turns[0])
    assert len(confirm) == 1 and not world.fake.applied  # nothing is written before the yes
    assert await world.say(cid, turns[1])
    assert check(world.shipment("AWB1"))
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, outcome)
    assert [w.status for w in await world.writes(cid)] == [WriteStatus.CONFIRMED]
    if reason == "ADDRESS_ISSUE":
        assert not world.provider.seen  # address text never reaches the model
    events = await world.events(cid)
    assert {"CONVERSATION_OPENED", "CONFIRM_REQUESTED", "CONFIRMED", "WRITE_CONFIRMED"} <= set(events)


async def test_a_bad_pincode_is_asked_again(world) -> None:
    world.ndr("AWB1", "ADDRESS_ISSUE")
    cid, _ = await world.start("AWB1")
    [asked] = await world.say(cid, "flat 2, Green Lane, near City Mall, pincode 41102")
    assert "fewer than 6" in asked
    [confirm] = await world.say(cid, "sorry, 411021 hai")
    assert "411021" in confirm


async def test_a_lost_response_gives_one_booking(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    await world.say(cid, "day after tomorrow morning")
    world.fake.script.append("lost")
    [done] = await world.say(cid, "yes")
    assert "booked" in done
    assert world.fake.applied["AWB1", "reattempt"] == 1
    assert (await world.conversation(cid)).outcome is Outcome.RESCUED_REATTEMPT
    assert "WRITE_REPLAYED" in await world.events(cid)


# ----------------------------------------------------------------------------------------- the contract


async def test_the_bodies_are_the_contract_and_a_repeat_start_returns_the_same(world) -> None:
    world.ndr("AWB1")
    first = await world.post("", {"awb": "AWB1", "tms_api_key": GRADER})
    assert set(first.json()) == {"conversation_id", "messages"}
    assert [set(m) for m in first.json()["messages"]] == [{"text"}]
    again = await world.post("", {"awb": "AWB1", "tms_api_key": GRADER})
    assert again.status_code == 201 and again.json() == first.json()


async def test_start_errors(world) -> None:
    world.ndr("AWB1")
    world.fake.tenants[GRADER].ndrs["AWB1"]["status"] = "closed"
    for body, status, code in (
        ({"awb": "AWB1", "tms_api_key": "wrong-fake-key"}, 401, "TMS_KEY_REJECTED"),
        ({"awb": "NOSUCH", "tms_api_key": GRADER}, 404, "NDR_NOT_FOUND"),
        ({"awb": "AWB1", "tms_api_key": GRADER}, 409, "NDR_CLOSED"),
    ):
        response = await world.post("", body)
        assert (response.status_code, response.json()["error"]["code"]) == (status, code)
    missing = await world.post("/nosuch/messages", {"text": "hi"})
    assert missing.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"


async def test_an_eval_session_survives_a_restart(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    world.web.eval_keys.release(cid)  # what a restart does to the key in memory
    assert await world.say(cid, "tomorrow evening")
    async with world.db.tx() as tx:
        stored = bytes(await tx.fetchval("SELECT key_enc FROM eval_key WHERE conversation_id = $1", cid))
    assert GRADER.encode() not in stored


async def test_an_expired_stored_key_ends_the_session_until_it_is_started_again(world) -> None:
    world.ndr("AWB1")
    cid, opener = await world.start("AWB1")
    world.web.eval_keys.release(cid)
    async with world.db.tx() as tx:
        await tx.execute("UPDATE eval_key SET expires_at = '2000-01-01Z'")
    response = await world.post(f"/{cid}/messages", {"text": "tomorrow evening"})
    assert (response.status_code, response.json()["error"]["code"]) == (409, "EVAL_SESSION_EXPIRED")
    assert await world.start("AWB1") == (cid, opener)
    assert await world.say(cid, "tomorrow evening")


async def test_after_a_booking_only_a_prepaid_switch_is_the_agents(world) -> None:  # SD-54, SD-55
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    await world.say(cid, "day after tomorrow morning")
    await world.say(cid, "yes")
    conv = await world.conversation(cid)
    async with world.db.tx() as tx:
        ndr = await NdrRepo().get(tx, conv.tenant_ref, conv.ndr_id)
    assert ndr.handled_by_us  # closed by us, whatever the TMS feed still says

    [confirm] = await world.say(cid, "ok switch me to online")
    assert "online payment" in confirm and not world.fake.applied["AWB1", "payment-mode"]
    [done] = await world.say(cid, "yes")
    assert "switched to online payment" in done
    assert world.shipment("AWB1")["payment_mode"] == "PREPAID_PENDING"
    assert world.shipment("AWB1")["next_attempt"] == {"date": "2026-12-26", "slot": "morning"}
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.RESCUED_REATTEMPT)

    [stands] = await world.say(cid, "tomorrow evening")  # any other request goes to ops
    assert "can't be changed in this chat" in stands
    conv = await world.conversation(cid)
    assert (conv.needs_ops, conv.needs_ops_reason) == (True, "change_request")
    assert world.fake.applied["AWB1", "reattempt"] == 1


# -------------------------------------------------------------------------------------------------- STOP


async def test_stop_after_a_booking_opts_out_only_then_silence(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    await world.say(cid, "day after tomorrow morning")
    await world.say(cid, "yes")
    [confirm] = await world.say(cid, "STOP")
    assert "not send you any more" in confirm
    shipment = world.shipment("AWB1")
    assert shipment["opted_out"] and shipment["status"] == "REATTEMPT_SCHEDULED"
    assert not world.fake.applied["AWB1", "rto"]
    assert await world.say(cid, "tomorrow evening") == []
    assert await world.say(cid, "STOP") == []
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.OPTED_OUT)
    assert world.fake.applied["AWB1", "opt-out"] == 1


async def test_stop_that_lands_mid_turn_blocks_the_reply(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    stop_id = []

    async def stop_arrives() -> None:
        stop_id.append(
            await world.inbound.accept(
                InboundMessage(ChannelName("eval"), cid, new_ulid(), "STOP", world.clock.now())
            )
        )

    world.provider.during = stop_arrives
    assert await world.say(cid, "day after tomorrow morning") == []
    blocked = [m for m in await world.messages(cid) if m.delivery == "blocked"]
    assert [m.block_reason for m in blocked] == ["opted_out"]
    await world.turns.handle_inbound(cid, stop_id[0], deadline=Deadline.after(world.clock, 30))
    delivered = [m.kind for m in await world.messages(cid) if m.delivery == "awaiting_pickup"]
    assert delivered == ["stop_confirm"]
    assert world.shipment("AWB1")["opted_out"]


async def take_over(world, cid: str) -> None:
    async with world.db.tx() as tx:
        await ConversationRepo().set_mode(
            tx, cid, expected_version=None, mode=Mode.HUMAN, assigned_to=None, allow_from_user=None
        )


async def test_a_takeover_mid_turn_blocks_the_reply_and_stop_still_works(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    world.provider.during = lambda: take_over(world, cid)
    assert await world.say(cid, "day after tomorrow morning") == []
    assert [m.block_reason for m in await world.messages(cid) if m.delivery == "blocked"] == ["human_mode"]
    assert (await world.conversation(cid)).mode is Mode.HUMAN
    assert await world.say(cid, "tomorrow evening") == []  # stored, never answered

    [confirm] = await world.say(cid, "STOP")  # SD-32
    assert "not send you any more" in confirm
    assert world.shipment("AWB1")["opted_out"]
    assert (await world.conversation(cid)).mode is Mode.HUMAN


async def test_two_messages_at_once_are_handled_one_after_the_other(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    world.provider.pause = 0.05
    first = asyncio.create_task(world.say(cid, "day after tomorrow morning"))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(world.say(cid, "tomorrow evening"))
    replies = await asyncio.gather(first, second)
    assert all(len(r) == 1 and "confirm" in r[0].lower() for r in replies)
    assert "26" in replies[0][0] and "25" in replies[1][0]


# ------------------------------------------------------------------------------------ jobs and recovery


async def test_silence_gets_one_reminder_then_the_desk(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    await world.clock.sleep(301)
    await world.drain()
    assert (await world.conversation(cid)).state is State.REMINDED
    await world.clock.sleep(301)
    await world.drain()
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome_reason, conv.needs_ops) == (State.HANDED_OVER, "no_reply", True)
    assert [m.kind for m in await world.messages(cid)] == ["opener", "reminder"]
    assert not world.fake.applied


async def test_a_crash_before_the_tms_call_books_once_and_confirms_once(world) -> None:
    cid = await world.webchat("AWB1")
    for text in ("day after tomorrow morning", "yes"):
        message_id = await world.chat(cid, text)
        if text == "yes":

            async def crash(*args, **kwargs):
                raise RuntimeError("killed")

            execute, world.writeback.execute = world.writeback.execute, crash
            with pytest.raises(RuntimeError):
                await world.turns.handle_inbound(cid, message_id, deadline=Deadline.after(world.clock, 30))
            world.writeback.execute = execute
        else:
            await world.turns.handle_inbound(cid, message_id, deadline=Deadline.after(world.clock, 30))
    assert (await world.conversation(cid)).state is State.WRITING

    async with world.db.tx() as tx:  # column defaults use real time, not the test's
        await tx.execute("UPDATE write_action SET created_at = $1", world.clock.now())
    await world.clock.sleep(120)
    await world.maintenance.run_once()
    await world.drain()
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.RESCUED_REATTEMPT)
    assert world.fake.applied["AWB1", "reattempt"] == 1
    assert sum("booked" in m.text for m in await world.messages(cid) if m.direction == "out") == 1
    await world.turns.on_write_settled(cid, (await world.writes(cid))[0].id)  # again: no effect
    assert sum("booked" in m.text for m in await world.messages(cid) if m.direction == "out") == 1


async def test_the_desk_can_book_and_opt_out(world) -> None:
    cid = await world.webchat("AWB1")
    await take_over(world, cid)
    lead = SimpleNamespace(id=1, role="ops_lead")
    async with world.db.tx() as tx:
        await tx.execute(
            "INSERT INTO ops_user (id, username, password_hash, role) OVERRIDING SYSTEM VALUE "
            "VALUES (1, 'demo-lead', 'not-a-hash', 'ops_lead')"
        )
    before = len(await world.messages(cid))
    booked = await world.turns.desk_action(
        cid,
        lead,
        "reattempt",
        {"date": "2026-12-26", "slot": "morning"},
        deadline=Deadline.after(world.clock, 20),
    )
    assert booked.status is WriteStatus.CONFIRMED
    assert (await world.conversation(cid)).outcome is Outcome.RESCUED_REATTEMPT

    opted = await world.turns.desk_action(
        cid, lead, "opt_out", {}, deadline=Deadline.after(world.clock, 20)
    )
    assert opted.status is WriteStatus.CONFIRMED and world.shipment("AWB1", OWN)["opted_out"]
    assert len(await world.messages(cid)) == before  # no agent message for a desk action


async def test_a_stop_whose_opt_out_fails_first_is_finished_by_the_job(world) -> None:
    cid = await world.webchat("AWB1")
    message_id = await world.chat(cid, "STOP")
    world.fake.script.extend(["500"] * 4)
    await world.turns.handle_inbound(cid, message_id, deadline=Deadline.after(world.clock, 30))
    assert (await world.conversation(cid)).state is State.STOPPING
    await world.clock.sleep(120)
    await world.maintenance.run_once()
    await world.drain()
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.OPTED_OUT)
    assert world.fake.applied["AWB1", "opt-out"] == 1


@pytest.mark.parametrize("booking_fails", [False, True])
async def test_stop_while_a_booking_is_pending_sends_the_booking_first(world, booking_fails) -> None:
    cid = await world.webchat("AWB1")
    for text in ("day after tomorrow morning", "yes", "STOP"):
        message_id = await world.chat(cid, text)
        if text == "yes":
            world.fake.script.extend(["500"] * 4)
        await world.turns.handle_inbound(cid, message_id, deadline=Deadline.after(world.clock, 30))
        if text == "yes":
            assert (await world.conversation(cid)).state is State.WRITING
            if booking_fails:
                world.shipment("AWB1", OWN)["opted_out"] = True  # the TMS will refuse it
    await world.clock.sleep(120)
    await world.maintenance.run_once()
    await world.drain()
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.OPTED_OUT)
    assert world.fake.applied["AWB1", "reattempt"] == (0 if booking_fails else 1)
    assert world.fake.applied["AWB1", "opt-out"] == 1
    assert (conv.needs_ops, conv.needs_ops_reason) == (
        (True, "stop_write_failed") if booking_fails else (False, None)
    )


async def test_an_ndr_closed_elsewhere_closes_quietly(world) -> None:
    cid = await world.webchat("AWB1")
    await world.turns.on_ndr_closed(cid)
    assert (await world.conversation(cid)).outcome is Outcome.CLOSED_IN_TMS
    assert len(await world.messages(cid)) == 1 and not world.fake.applied


async def test_an_opted_out_contact_is_not_contacted(world) -> None:
    world.ndr("AWB1")
    cid, _ = await world.start("AWB1")
    await world.say(cid, "STOP")
    world.ndr("AWB2")
    other, opener = await world.start("AWB2")
    assert opener == []
    conv = await world.conversation(other)
    assert (conv.outcome, conv.outcome_reason, conv.opened_at) == (
        Outcome.OPTED_OUT,
        "suppressed_contact",
        None,
    )
