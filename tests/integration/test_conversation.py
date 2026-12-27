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
from app.core.enums import (
    Action,
    ChannelName,
    Flow,
    JobKind,
    Mode,
    Outcome,
    ReasonReading,
    State,
    WriteStatus,
)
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
from app.llm.types import ProviderError, ProviderResult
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
    "and i will pay online": wire(
        "schedule", day_kind="relative", offset_days=1, slot="evening", also="prepaid"
    ),
    "day after tomorrow morning": wire("schedule", day_kind="relative", offset_days=2, slot="morning"),
    "tomorrow morning": wire("schedule", day_kind="relative", offset_days=1, slot="morning"),
    "tomorrow evening": wire("schedule", day_kind="relative", offset_days=1, slot="evening"),
    "switch me to online": wire("accept_prepaid"),
    "never ordered": wire("not_ordered"),
    "wrong number": wire("wrong_number"),
    "why was it": wire("ask_why"),
    "refund my last order": wire("other_request"),
    "any discount": wire("discount_or_refund"),
    "bring it again": wire("schedule"),
    "call me": wire("callback_request"),
    "cricket": wire("off_topic"),
    "address is not right": wire("give_reason", refusal_reason="address_wrong"),
    "you idiot": wire("abuse"),
}


def bookable_day(days_ahead: int) -> str:
    """"tomorrow" or "day after tomorrow", for tests on the real clock. Re-attempts cannot fall on a
    Sunday, so when the day asked for is one, this names the other."""
    if (datetime.now(IST) + timedelta(days=days_ahead)).weekday() == 6:
        days_ahead = 3 - days_ahead
    return "tomorrow" if days_ahead == 1 else "day after tomorrow"


class ScriptedProvider:
    """Answers by a phrase of the message, and reads every reason code as ``reading``. ``during`` runs
    once, in the middle of a turn."""
    spec = DEEPSEEK_FLASH

    name = "scripted"
    model = "scripted-1"

    def __init__(self) -> None:
        self.during = None
        self.pause = 0.0
        self.seen: list[str] = []
        self.asked: list[dict] = []  # the whole input of every call about a message
        self.reasons: list[dict] = []  # and of every call about a reason code
        self.reading, self.confidence = "UNKNOWN", 0.95
        self.down = False

    async def complete_json(self, *, system, user, schema, timeout_s) -> ProviderResult:
        asked = json.loads(user)
        if "message" in asked:
            self.seen.append(asked["message"])
            self.asked.append(asked)
        else:
            self.reasons.append(asked)
        if self.during:
            hook, self.during = self.during, None
            await hook()
        await asyncio.sleep(self.pause)
        if self.down:
            raise ProviderError("misconfigured")
        if "message" not in asked:
            answer = {"reading": self.reading, "confidence": self.confidence}
            return ProviderResult(json.dumps(answer), self.model, 10, 5, 0, 1, None)
        message = asked["message"]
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

    async def webchat(
        self, awb: str, *, open_: bool = True, payment_mode: str = "COD", phone="9000000001", **raw
    ) -> str:
        """A conversation of our own tenant, opened as ingestion will do it. ``raw`` puts the TMS's own
        ``reason_code``, ``courier_remark`` and ``preferred_language`` in the database as they are."""
        item = self.ndr(awb, key=OWN)
        tenant = tenant_ref_for(SecretStr(OWN))
        async with self.db.tx() as tx:
            contact = await ContactRepo(CRYPTO).upsert(
                tx, tenant, phone, "Demo", raw.get("preferred_language")
            )
            await ShipmentRepo().ensure(tx, tenant, awb)
            await NdrRepo().upsert(
                tx,
                NewNdr(
                    tenant_ref=tenant,
                    ndr_id=item["ndr_id"],
                    awb=awb,
                    brand="Plum",
                    reason_code=raw.get("reason_code", item["reason_code"]),
                    courier_remark=raw.get("courier_remark"),
                    attempt_no=1,
                    attempted_at=self.clock.now(),
                    payment_mode=payment_mode,
                    cod_amount=399 if payment_mode == "COD" else None,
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
        if open_:
            await self.open(conv.id)
        return conv.id

    async def open(self, cid: str) -> None:
        await self.turns.start(cid, deadline=Deadline.after(self.clock, 30))

    async def chat(self, cid: str, text: str) -> str:
        return await self.inbound.accept(
            InboundMessage(ChannelName("webchat"), cid, new_ulid(), text, self.clock.now())
        )

    async def sent(self, cid: str) -> list[str]:
        """What the agent has said, without what the gate blocked."""
        return [m.text for m in await self.messages(cid) if m.direction == "out" and m.delivery != "blocked"]

    async def tell(self, cid: str, text: str) -> list[str]:
        """One message in the web chat, and what the agent answered."""
        before = len(await self.sent(cid))
        message_id = await self.chat(cid, text)
        await self.turns.handle_inbound(cid, message_id, deadline=Deadline.after(self.clock, 30))
        return (await self.sent(cid))[before:]

    async def jobs(self) -> list[str]:
        async with self.db.tx() as tx:
            found = await tx.fetch("SELECT kind FROM job WHERE status = 'queued' ORDER BY kind")
        return [row["kind"] for row in found]

    async def ndr_row(self, cid: str):
        conv = await self.conversation(cid)
        async with self.db.tx() as tx:
            return await NdrRepo().get(tx, conv.tenant_ref, conv.ndr_id)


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


async def test_an_address_in_several_messages_keeps_its_house_number(world) -> None:
    world.ndr("AWB1", "ADDRESS_ISSUE")
    cid, _ = await world.start("AWB1")
    [ask] = await world.say(cid, "Flat 9")
    assert "house or flat number" not in ask  # it has been understood
    for text in ("2nd Cross, Kamaraj Nagar", "near SBI ATM"):
        await world.say(cid, text)
    [confirm] = await world.say(cid, "411045")
    assert "Flat 9, 2nd Cross, Kamaraj Nagar" in confirm
    [confirm] = await world.say(cid, "haan, par flat 303 hai")  # a correction, not a yes
    assert "flat 303, 2nd Cross, Kamaraj Nagar" in confirm
    assert not world.fake.applied
    await world.say(cid, "haan")
    address = world.shipment("AWB1")["address"]
    assert address["line1"] == "flat 303, 2nd Cross, Kamaraj Nagar"
    assert (address["landmark"], address["pincode"]) == ("SBI ATM", "411045")
    assert not world.provider.seen  # address text never reaches the model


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


@pytest.mark.parametrize("taken", [True, False])
async def test_a_closure_noticed_before_our_own_result_is_applied(world, taken) -> None:
    """The booking settled, the process died, and the poller saw the NDR leave the open list."""
    cid = await world.webchat("AWB1")
    await world.tell(cid, "day after tomorrow morning")
    message_id = await world.chat(cid, "yes")

    async def crash(*args, **kwargs):
        raise RuntimeError("killed")

    apply_results, world.turns._apply_results = world.turns._apply_results, crash
    world.fake.script.extend([] if taken else ["422"])
    with pytest.raises(RuntimeError):
        await world.turns.handle_inbound(cid, message_id, deadline=Deadline.after(world.clock, 30))
    world.turns._apply_results = apply_results
    assert (await world.conversation(cid)).state is State.WRITING

    await world.turns.on_ndr_closed(cid)
    conv = await world.conversation(cid)
    outcome = Outcome.RESCUED_REATTEMPT if taken else Outcome.CLOSED_IN_TMS
    assert (conv.state, conv.outcome) == (State.CLOSED, outcome)
    assert sum("booked" in text for text in await world.sent(cid)) == taken
    for write in await world.writes(cid):
        await world.turns.on_write_settled(cid, write.id)  # the job still comes: no effect
    assert (await world.conversation(cid)).outcome is outcome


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


# ------------------------------------------------------------ the TMS's own reason and language (SD-58)

UNKNOWN_REASON = {"reason_code": "xq7 zz", "courier_remark": "bla"}


@pytest.mark.parametrize("raw", ["Address issue", " address-issue ", "ADDRESS_ISSUE"])
async def test_one_of_our_codes_in_another_spelling_needs_no_model(world, raw) -> None:
    cid = await world.webchat("AWB1", reason_code=raw)
    conv = await world.conversation(cid)
    assert (conv.state, conv.flow, conv.understood_reason) == (State.OPENED, Flow.ADDRESS, None)
    assert not world.provider.reasons and len(await world.sent(cid)) == 1


@pytest.mark.parametrize(
    ("reading", "flow"),
    [
        ("CUSTOMER_NOT_REACHABLE", Flow.RESCHEDULE),
        ("FUTURE_DELIVERY_REQUESTED", Flow.RESCHEDULE),
        ("ADDRESS_ISSUE", Flow.ADDRESS),
        ("COD_NOT_READY", Flow.PREPAID),
        ("CUSTOMER_REFUSED", Flow.REFUSAL),
    ],
)
async def test_an_unfamiliar_code_opens_with_the_reason_it_was_read_as(world, reading, flow) -> None:
    ours = await world.webchat("AWB1", reason_code=reading, phone="9000000002")
    world.provider.reading = reading
    cid = await world.webchat("AWB2", reason_code="Code 17b", courier_remark="as the courier wrote it")
    conv = await world.conversation(cid)
    assert (conv.state, conv.flow, conv.understood_reason) == (State.OPENED, flow, ReasonReading(reading))
    assert await world.sent(cid) == await world.sent(ours)
    assert world.provider.reasons == [
        {"reason_code": "Code 17b", "courier_remark": "as the courier wrote it"}
    ]
    assert "REASON_READ" in await world.events(cid)
    await world.open(cid)  # the job runs again
    assert len(await world.sent(cid)) == 1 and len(world.provider.reasons) == 1


async def test_the_reading_is_used_for_the_rest_of_the_conversation(world) -> None:
    world.provider.reading = "CUSTOMER_NOT_REACHABLE"
    cid = await world.webchat("AWB1", reason_code="Phone switched off")
    [again] = await world.tell(cid, "why was it not delivered?")
    assert "clear reason" not in again  # we do know the cause


@pytest.mark.parametrize("case", ["gibberish", "unsure", "model down", "no cash was due"])
async def test_a_reason_nobody_understands_opens_with_the_general_question(world, case) -> None:
    provider, payment_mode = world.provider, "COD"
    match case:
        case "unsure":
            provider.reading, provider.confidence = "ADDRESS_ISSUE", 0.4
        case "model down":
            provider.down = True
        case "no cash was due":
            provider.reading, payment_mode = "COD_NOT_READY", "PREPAID"
    cid = await world.webchat("AWB1", payment_mode=payment_mode, **UNKNOWN_REASON)
    conv = await world.conversation(cid)
    assert (conv.state, conv.flow, conv.understood_reason) == (
        State.OPENED, Flow.GENERAL, ReasonReading.UNKNOWN,
    )  # fmt: skip
    [opener] = await world.sent(cid)
    assert "AWB1" in opener and "Kurta" in opener and "Pune 411021" in opener
    assert "Test Lane" in opener and "1, Test" not in opener  # never the house number (SD-59)
    assert ("399" in opener) is (payment_mode == "COD")
    assert "xq7" not in opener and len(provider.reasons) == 1


async def test_an_empty_reason_and_remark_ask_no_model(world) -> None:
    cid = await world.webchat("AWB1", reason_code=" ", courier_remark="")
    assert (await world.conversation(cid)).flow is Flow.GENERAL and not world.provider.reasons
    cid = await world.webchat("AWB2", reason_code=" ", courier_remark="gate was locked")
    assert world.provider.reasons == [{"reason_code": " ", "courier_remark": "gate was locked"}]


@pytest.mark.parametrize(
    ("raw", "language"), [("Hindi", "hi"), ("hi-Latn", "hinglish"), ("python", "en"), ("", "en")]
)
async def test_the_opener_is_in_the_language_the_tms_names(world, raw, language) -> None:
    cid = await world.webchat("AWB1", preferred_language=raw, **UNKNOWN_REASON)
    assert (await world.conversation(cid)).language == language
    assert len(await world.sent(cid)) == 1


async def test_no_model_call_for_a_contact_who_opted_out_or_a_conversation_under_takeover(world) -> None:
    await world.tell(await world.webchat("AWB1"), "STOP")
    opted_out = await world.webchat("AWB2", **UNKNOWN_REASON)
    assert (await world.conversation(opted_out)).outcome is Outcome.OPTED_OUT
    taken = await world.webchat("AWB3", open_=False, phone="9000000002", **UNKNOWN_REASON)
    await take_over(world, taken)
    await world.open(taken)
    assert (await world.conversation(taken)).state is State.NEW
    assert not world.provider.reasons and not await world.sent(opted_out) + await world.sent(taken)


@pytest.mark.parametrize("arrives", ["stop", "takeover"])
async def test_what_happens_while_the_model_reads_the_reason_is_not_missed(world, arrives) -> None:
    other = await world.webchat("AWB1")
    cid = await world.webchat("AWB2", open_=False, **UNKNOWN_REASON)
    world.provider.during = lambda: world.tell(other, "STOP") if arrives == "stop" else take_over(world, cid)
    await world.open(cid)
    assert await world.sent(cid) == []
    conv = await world.conversation(cid)
    assert (conv.state, conv.opened_at) == (State.CLOSED if arrives == "stop" else State.NEW, None)


# ------------------------------------------------------------------- a reason nobody can fix (SD-60, SD-63)


async def not_fixable(world) -> str:
    world.provider.reading = "NOT_FIXABLE"
    return await world.webchat("AWB1", reason_code="Parcel damaged in transit")


async def test_a_reason_the_customer_cannot_fix_goes_to_ops_unseen(world) -> None:
    cid = await not_fixable(world)
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome, conv.outcome_reason) == (
        State.HANDED_OVER, Outcome.HANDED_OVER, "not_fixable",
    )  # fmt: skip
    assert (conv.needs_ops, conv.needs_ops_reason, conv.opened_at) == (True, "not_fixable", None)
    assert conv.understood_reason is ReasonReading.NOT_FIXABLE
    await world.open(cid)
    assert not await world.messages(cid) and not await world.jobs() and len(world.provider.reasons) == 1
    events = await world.events(cid)
    assert events.count("HANDED_OVER") == 1 and "CONVERSATION_OPENED" not in events


async def test_a_hand_over_only_ops_can_settle_gets_no_more_answers(world) -> None:
    unseen = await not_fixable(world)
    world.provider.reading = "UNKNOWN"
    stranger = await world.webchat("AWB2", phone="9000000002", **UNKNOWN_REASON)
    [sorry] = await world.tell(stranger, "wrong number, I am not that person")
    assert "ignore this chat" in sorry
    for cid, reason in ((unseen, "not_fixable"), (stranger, "wrong_number")):
        for text in ("tomorrow evening please", "yes", "call me", "you idiot", "cricket"):
            assert await world.tell(cid, text) == []
        for kind in ("reminder", "handover"):
            await world.turns.on_timer(cid, kind)
        conv = await world.conversation(cid)
        assert (conv.state, conv.outcome_reason) == (State.HANDED_OVER, reason)
        assert (conv.needs_ops, conv.needs_ops_reason, conv.abuse_flag) == (True, reason, True)
        assert not await world.writes(cid)

        [confirm] = await world.tell(cid, "STOP")
        assert "not send you any more" in confirm
        conv = await world.conversation(cid)
        assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.OPTED_OUT)
        assert (conv.needs_ops, conv.needs_ops_reason) == (True, reason)  # the parcel is still with ops
    assert world.shipment("AWB1", OWN)["opted_out"] and world.shipment("AWB2", OWN)["opted_out"]


async def test_the_desk_books_and_the_tms_closes_after_a_silent_hand_over(world) -> None:
    cid = await not_fixable(world)
    lead = await demo_lead(world)
    await world.turns.desk_action(
        cid, lead, "reattempt", {"date": "2026-12-26", "slot": "morning"},
        deadline=Deadline.after(world.clock, 20),
    )  # fmt: skip
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.RESCUED_REATTEMPT)
    assert not await world.messages(cid)
    other = await world.webchat("AWB2", phone="9000000002", **UNKNOWN_REASON)
    await world.tell(other, "wrong number")
    await world.turns.on_ndr_closed(other)
    conv = await world.conversation(other)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.CLOSED_IN_TMS)
    assert await world.tell(other, "tomorrow evening") == []


async def demo_lead(world) -> SimpleNamespace:
    async with world.db.tx() as tx:
        await tx.execute(
            "INSERT INTO ops_user (id, username, password_hash, role) OVERRIDING SYSTEM VALUE "
            "VALUES (1, 'demo-lead', 'not-a-hash', 'ops_lead')"
        )
    return SimpleNamespace(id=1, role="ops_lead")


# ------------------------------------------------------------------------------ the general flow (SD-59)


async def test_the_general_flow_from_opener_to_a_booking(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [options] = await world.tell(cid, "yes")
    assert "What would you like us to do" in options and not world.provider.seen  # read by the rules
    [day] = await world.tell(cid, "bring it again")
    assert "Which day" in day
    [confirm] = await world.tell(cid, "tomorrow evening")
    assert "25" in confirm and not world.fake.applied
    [done] = await world.tell(cid, "yes")
    assert "booked" in done
    assert world.shipment("AWB1", OWN)["next_attempt"] == {"date": "2026-12-25", "slot": "evening"}
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.RESCUED_REATTEMPT)
    asked = world.provider.asked
    assert [(a["flow"], a["expecting"]) for a in asked] == [
        ("generic", ["reason"]),
        ("reschedule", ["day", "slot"]),
    ]


async def test_everything_said_at_once_goes_straight_to_the_confirmation(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [confirm] = await world.tell(cid, "yes, come tomorrow evening")
    assert "25" in confirm and (await world.conversation(cid)).state is State.CONFIRMING


async def test_details_that_are_wrong_lead_to_the_address(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [what] = await world.tell(cid, "no")
    assert "Which part is not right" in what
    [ask] = await world.tell(cid, "the address is not right")
    assert "pincode" in ask
    seen = len(world.provider.seen)
    [confirm] = await world.tell(cid, "flat 2, Green Lane, near City Mall, pincode 411045")
    assert "411045" in confirm and len(world.provider.seen) == seen  # address text stays with us
    await world.tell(cid, "yes")
    assert world.shipment("AWB1", OWN)["address"]["pincode"] == "411045"


async def test_an_order_nobody_placed_is_cancelled_only_after_asking_whose_it_is(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [whose] = await world.tell(cid, "I never ordered this")
    assert "wrong number" in whose
    [confirm] = await world.tell(cid, "I never ordered this")
    assert world.provider.asked[-1]["expecting"] == ["whose_order"]
    assert "cancel" in confirm.lower() and not world.fake.applied
    await world.tell(cid, "yes")
    assert world.shipment("AWB1", OWN)["status"] == "RTO_CONFIRMED"


async def test_a_prepaid_order_is_not_offered_online_payment(world) -> None:
    cid = await world.webchat("AWB1", payment_mode="PREPAID", **UNKNOWN_REASON)
    for text in ("yes", "any discount?", "switch me to online"):
        [reply] = await world.tell(cid, text)
        assert "online" not in reply.lower(), text


async def test_we_do_not_make_up_a_cause(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [offer] = await world.tell(cid, "why was it not delivered?")
    assert "don't have a clear reason" in offer and "Which day" in offer
    assert (await world.conversation(cid)).flow is Flow.RESCHEDULE


async def test_silence_and_a_late_answer_in_the_general_flow(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    await deliver(world, cid)
    for state in (State.REMINDED, State.HANDED_OVER):
        await world.clock.sleep(24 * 3600)
        await world.drain()
        assert (await world.conversation(cid)).state is state
    [options] = await world.tell(cid, "yes")  # answers the opener, a day late
    assert "What would you like us to do" in options
    conv = await world.conversation(cid)
    assert (conv.state, conv.needs_ops, conv.outcome) == (State.COLLECTING, False, None)


async def test_silence_after_a_reply_gets_one_reminder_and_then_goes_to_ops(world) -> None:
    cid = await world.webchat("AWB1")
    await deliver(world, cid)
    [confirm] = await world.tell(cid, "tomorrow evening please")
    await world.clock.sleep(12 * 3600)
    await world.drain()
    conv = await world.conversation(cid)
    assert conv.state is State.CONFIRMING and conv.reminder_sent_at is not None
    reminder = (await world.sent(cid))[-1]  # it repeats the open question
    assert "not heard from you" in reminder and confirm in reminder
    await world.clock.sleep(12 * 3600)
    await world.drain()
    conv = await world.conversation(cid)
    assert (conv.state, conv.needs_ops_reason) == (State.HANDED_OVER, "no_reply")
    assert not await world.writes(cid)


async def test_a_day_with_online_payment_makes_both_fixes_each_with_its_own_yes(world) -> None:
    cid = await world.webchat("AWB1")
    await world.tell(cid, "tomorrow evening, and I will pay online")
    [booked] = await world.tell(cid, "yes")
    assert "online" in booked.lower()  # the second question comes with the booking
    await world.tell(cid, "yes")
    assert [(w.action, w.status) for w in await world.writes(cid)] == [
        (Action.REATTEMPT, WriteStatus.CONFIRMED),
        (Action.PAYMENT_MODE, WriteStatus.CONFIRMED),
    ]


async def test_a_lost_parcel_goes_to_ops_even_with_a_fixable_reason(world) -> None:
    cid = await world.webchat("AWB1", courier_remark="parcel lost")
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome_reason) == (State.HANDED_OVER, "not_fixable")
    assert not await world.messages(cid)


async def deliver(world, cid: str) -> None:
    """What the outbox and the browser do."""
    async with world.db.tx() as tx:
        await tx.execute(
            "UPDATE message SET delivery = 'sent', sent_at = now() "
            "WHERE conversation_id = $1 AND direction = 'out' AND delivery <> 'blocked'",
            cid,
        )


@pytest.mark.parametrize(
    ("text", "outcome", "reason"),
    [
        ("STOP", Outcome.OPTED_OUT, None),
        ("you idiot", Outcome.ABUSE_CLOSED, None),
        ("call me instead", Outcome.HANDED_OVER, "callback_request"),
        ("refund my last order", Outcome.HANDED_OVER, "other_request"),
    ],
)
async def test_the_interrupts_work_in_the_general_flow(world, text, outcome, reason) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    assert len(await world.tell(cid, text)) == 1
    conv = await world.conversation(cid)
    assert (conv.outcome, conv.outcome_reason, conv.needs_ops) == (outcome, reason, reason is not None)
    if text == "you idiot":  # SD-76: more of the same gets no answer, the delivery carries on
        assert await world.tell(cid, "cricket") == []
        [confirm] = await world.tell(cid, "tomorrow evening")
        assert "Please confirm" in confirm


async def test_a_takeover_in_the_general_flow_silences_the_agent(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    await take_over(world, cid)
    assert await world.tell(cid, "yes") == [] and await world.tell(cid, "wrong number") == []
    conv = await world.conversation(cid)
    assert (conv.state, conv.mode, conv.outcome) == (State.OPENED, Mode.HUMAN, None)


async def test_an_ndr_that_closes_during_the_general_question(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    await world.turns.on_ndr_closed(cid)
    assert (await world.conversation(cid)).outcome is Outcome.CLOSED_IN_TMS
    assert await world.tell(cid, "yes") == []


# -------------------------------------------------------------------- off-topic, and writing again (SD-61)


async def close_off_topic(world, awb: str = "AWB1", **raw) -> str:
    cid = await world.webchat(awb, **(raw or UNKNOWN_REASON))
    for _ in range(2):
        [steer] = await world.tell(cid, "what about the cricket?")
        assert "only help with this delivery" in steer
    [bye] = await world.tell(cid, "what about the cricket?")
    assert "closing this chat" in bye and "00000" in bye  # the ops contact
    return cid


async def test_the_third_off_topic_message_closes_and_the_delivery_reopens(world) -> None:
    cid = await close_off_topic(world)
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome, conv.needs_ops) == (State.CLOSED, Outcome.OFF_TOPIC_CLOSED, False)
    assert conv.resolved_at and (await world.ndr_row(cid)).handled_by_us
    for text in ("cricket?", "ok thanks", "yes", "no", "any discount?", "you idiot"):
        assert await world.tell(cid, text) == [], text
    assert (await world.conversation(cid)).outcome is Outcome.OFF_TOPIC_CLOSED

    [confirm] = await world.tell(cid, "come tomorrow evening")
    assert "25" in confirm
    assert world.provider.asked[-1]["state"] == "COLLECTING"  # CLOSED would mean that a booking is done
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome, conv.resolved_at, conv.tries) == (State.CONFIRMING, None, None, {})
    assert not (await world.ndr_row(cid)).handled_by_us
    assert "CONVERSATION_RESUMED" in await world.events(cid)
    await world.tell(cid, "yes")
    assert (await world.conversation(cid)).outcome is Outcome.RESCUED_REATTEMPT
    assert (await world.ndr_row(cid)).handled_by_us
    assert world.fake.applied["AWB1", "reattempt"] == 1


async def test_off_topic_counts_only_in_a_row_and_keeps_the_proposal(world) -> None:
    cid = await world.webchat("AWB1")
    await world.tell(cid, "tomorrow evening")
    for _ in range(2):
        [again] = await world.tell(cid, "cricket")
        assert "only help with this delivery" in again and "25" in again  # the confirmation again
    await world.tell(cid, "tomorrow morning")
    [again] = await world.tell(cid, "cricket")
    assert "only help with this delivery" in again and "closing" not in again
    [done] = await world.tell(cid, "yes")
    assert "booked" in done
    assert world.shipment("AWB1", OWN)["next_attempt"]["slot"] == "morning"


@pytest.mark.parametrize(
    ("text", "reason"),
    [("call me", "callback_request"), ("refund my last order", "other_request"),
     ("wrong number", "wrong_number")],
)  # fmt: skip
async def test_after_an_off_topic_close_a_request_for_ops_reaches_them(world, text, reason) -> None:
    cid = await close_off_topic(world)
    assert len(await world.tell(cid, text)) == 1
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome, conv.outcome_reason) == (
        State.HANDED_OVER, Outcome.HANDED_OVER, reason,
    )  # fmt: skip
    assert (conv.needs_ops, conv.needs_ops_reason, conv.resolved_at) == (True, reason, None)
    assert not (await world.ndr_row(cid)).handled_by_us


async def test_a_reminder_that_was_due_does_not_follow_an_off_topic_close(world) -> None:
    cid = await close_off_topic(world)
    before = await world.sent(cid)
    await world.clock.sleep(24 * 3600)
    await world.drain()
    await world.turns.on_ndr_closed(cid)
    assert await world.sent(cid) == before
    assert (await world.conversation(cid)).outcome is Outcome.OFF_TOPIC_CLOSED


@pytest.mark.parametrize("why", ["closed in the TMS", "another conversation"])
async def test_an_ndr_that_is_no_longer_ours_to_talk_about_is_not_reopened(world, why) -> None:
    cid = await close_off_topic(world)
    conv = await world.conversation(cid)
    async with world.db.tx() as tx:
        if why == "closed in the TMS":
            assert await NdrRepo().mark_closed(tx, conv.tenant_ref, conv.ndr_id, world.clock.now())
        else:
            newer = NewConversation(
                id=new_ulid(), tenant_ref=conv.tenant_ref, ndr_id=conv.ndr_id,
                channel=conv.channel, flow=Flow.GENERAL,
            )  # fmt: skip
            assert await ConversationRepo().insert(tx, newer)
    asked = len(world.provider.asked)
    for text in ("tomorrow evening", "call me", "wrong number"):
        assert await world.tell(cid, text) == []
    assert (await world.conversation(cid)).state is State.CLOSED
    assert len(world.provider.asked) == asked  # nothing it says could change that

    [confirm] = await world.tell(cid, "STOP")
    assert "not send you any more" in confirm
    conv = await world.conversation(cid)
    assert (conv.state, conv.outcome) == (State.CLOSED, Outcome.OPTED_OUT)
    if why == "another conversation":  # only that one could run the TMS opt-out: the desk does it
        assert (conv.needs_ops, conv.needs_ops_reason) == (True, "stop_opt_out_failed")
        await world.open(newer.id)
        assert (await world.conversation(newer.id)).outcome is Outcome.OPTED_OUT
    else:
        assert world.shipment("AWB1", OWN)["opted_out"]


async def test_an_expired_key_ends_an_off_topic_close_but_not_a_booking(world) -> None:
    """Only the first can open again, and it needs the key to book."""
    world.ndr("AWB1")
    world.ndr("AWB2", phone="9000000003")
    chatty, _ = await world.start("AWB1")
    for _ in range(3):
        await world.say(chatty, "cricket")
    booked, _ = await world.start("AWB2")
    await world.say(booked, "tomorrow evening")
    await world.say(booked, "yes")
    async with world.db.tx() as tx:
        await tx.execute("UPDATE eval_key SET expires_at = '2000-01-01Z'")
    for cid in (chatty, booked):
        world.web.eval_keys.release(cid)
    response = await world.post(f"/{chatty}/messages", {"text": "tomorrow evening"})
    assert (response.status_code, response.json()["error"]["code"]) == (409, "EVAL_SESSION_EXPIRED")
    assert await world.say(booked, "ok") == []


async def test_what_the_model_reads_about_a_reason_is_masked_first(world) -> None:
    await world.webchat(
        "AWB1",
        reason_code="call 9000000001",
        courier_remark="Demo not at 1, Test Lane, Pune 411021, tried " + "9" * 170 + " and 98765 43210",
    )
    [asked] = world.provider.reasons
    sent = json.dumps(asked)
    for private in ("9000000001", "Demo", "Test Lane", "411021", "98765"):
        assert private not in sent, private
    assert "[phone number]" in sent and len(asked["courier_remark"]) <= 200


async def test_the_address_of_the_general_opener_does_not_reach_the_model(world) -> None:
    cid = await world.webchat("AWB1", **UNKNOWN_REASON)
    [opener] = await world.sent(cid)
    assert "Test Lane, Pune 411021" in opener
    await world.tell(cid, "is Test Lane, Pune 411021 far?")
    turn = json.dumps(world.provider.asked[-1])
    assert "could not be delivered" in turn  # the opener is one of the recent turns
    for private in ("Test Lane", "411021"):
        assert private not in turn
