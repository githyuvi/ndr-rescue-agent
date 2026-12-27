"""Write-back against PostgreSQL and the fault-injecting fake TMS: no double booking, and every write
ends final or pending with a job."""
# ruff: noqa: F401, F811  (fixtures are imported by name from virtual_time)

import asyncio
import random
from datetime import timedelta

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Action, ChannelName, Flow, JobKind, State, WriteStatus
from app.core.ids import new_ulid, tenant_ref_for
from app.core.records import NewConversation, NewNdr, Sealed
from app.core.writes import Confirmed, Failed, Pending, Reconciled, Refused, Rejected
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.history import TimelineRepo
from app.db.repos.ops import AlertRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.domain.dates import RTO_REASON
from app.jobs.handlers import register_write_handlers
from app.jobs.maintenance import Maintenance
from app.jobs.queue import JobQueue
from app.jobs.runner import JobRunner
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory, make_http_client, recorder_alerts
from app.tms.eval_keys import EvalKeyStore
from app.writeback import reads
from app.writeback.executor import WriteBack

from .fake_tms import FakeTms
from .virtual_time import clock, db

OWN = "fake-own-key-for-tests"
GRADER = "fake-grader-key-for-tests"
TENANT = tenant_ref_for(SecretStr(OWN))
CRYPTO = Crypto(SecretStr("A" * 43 + "="))
SLOT = {"date": "2026-12-26", "slot": "morning"}
ADDRESS = {"line1": "2, New Lane", "landmark": "Near park", "city": "Pune", "pincode": "411045"}


class World:
    """One process's worth of write-back, on the shared database, clock and fake TMS."""

    def __init__(self, db, clock, fake, http) -> None:
        self.db, self.clock, self.fake = db, clock, fake
        settings = Settings(tms_api_key=SecretStr(OWN), _env_file=None)
        self.recorder = Recorder()
        self.eval_keys = EvalKeyStore(CRYPTO, clock, settings.rate_ceilings, rng=random.Random(2))
        factory = TmsClientFactory(
            settings, http, db, clock, self.eval_keys, alerts=recorder_alerts(db, self.recorder)
        )
        self.queue = JobQueue(db, self.recorder, rng=random.Random(3))
        self.writeback = WriteBack(
            db, factory, self.queue, self.recorder, CRYPTO, clock, rng=random.Random(4)
        )
        self.settled: list[tuple[str, str]] = []
        handlers = {}
        register_write_handlers(handlers, db=db, writeback=self.writeback, listener=self)
        self.runner = JobRunner(self.queue, handlers)
        self.maintenance = Maintenance(db, self.recorder, self.writeback)

    async def on_write_settled(self, conversation_id: str, write_id: str) -> None:
        self.settled.append((conversation_id, write_id))

    async def conversation(self, i: int = 0, channel: str = "webchat", key: str = OWN):
        awb = f"FAKE{i:06d}"
        tenant = tenant_ref_for(SecretStr(key))
        async with self.db.tx() as tx:
            contact = await ContactRepo(CRYPTO).upsert(tx, tenant, f"98765{i:05d}", "Asha", "hi")
            await ShipmentRepo().ensure(tx, tenant, awb)
            await NdrRepo().upsert(
                tx,
                NewNdr(
                    tenant_ref=tenant,
                    ndr_id=f"NDR{i}",
                    awb=awb,
                    brand="Plum",
                    reason_code="CUSTOMER_NOT_REACHABLE",
                    attempt_no=1,
                    attempted_at=self.clock.now(),
                    payment_mode="COD",
                    contact_id=contact.id,
                    address=Sealed(blob=CRYPTO.seal("{}")),
                    items=[],
                    first_contact_deadline=self.clock.now(),
                    is_new=True,
                ),
            )
            conv = await ConversationRepo().insert(
                tx,
                NewConversation(
                    id=new_ulid(),
                    tenant_ref=tenant,
                    ndr_id=f"NDR{i}",
                    channel=ChannelName(channel),
                    flow=Flow.RESCHEDULE,
                    state=State.WRITING,
                ),
            )
        if channel == "eval":
            self.eval_keys.register(conv.id, SecretStr(key))
        return conv

    async def request(self, conv, action=Action.REATTEMPT, payload=SLOT, source="agent"):
        async with self.db.tx() as tx:
            return await self.writeback.request(tx, conv, action, payload, source=source)

    async def execute(self, handle, seconds: float = 20, **kwargs):
        return await self.writeback.execute(
            handle.write_id, deadline=Deadline.after(self.clock, seconds), **kwargs
        )

    async def row(self, write_id: str):
        async with self.db.tx() as tx:
            return await reads.get_write(tx, write_id)

    async def jobs(self, kind: JobKind, status: str = "queued") -> list:
        async with self.db.tx() as tx:
            return await tx.fetch(
                "SELECT * FROM job WHERE kind = $1 AND status = $2 ORDER BY due_at", kind, status
            )

    async def events(self, conv) -> list[str]:
        async with self.db.tx() as tx:
            records = await tx.fetch(
                "SELECT type FROM timeline_event WHERE conversation_id = $1 ORDER BY id", conv.id
            )
        return [r["type"] for r in records]

    async def alerts(self) -> list[str]:
        async with self.db.tx() as tx:
            return [a["kind"] for a in await AlertRepo().list_active(tx)]

    async def drain(self) -> None:
        while await self.runner.run_one():
            pass

    def posts(self, operation: str) -> int:
        return sum(m == "POST" and p.endswith("/" + operation) for m, p in self.fake.requests)

    def reads_of(self, awb: str) -> int:
        return self.fake.requests.count(("GET", f"/v1/shipments/{awb}"))


@pytest.fixture
async def fake(clock):
    server = FakeTms(clock, seed=7)
    server.add_tenant(OWN, shipments=40)
    server.add_tenant(GRADER)
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


@pytest.fixture
async def world(db, clock, fake):
    async with make_http_client(fake.url) as http:
        yield World(db, clock, fake, http)


async def assert_one_booking(world: World, awb: str = "FAKE000000") -> None:
    assert world.fake.applied[awb, "reattempt"] == 1


# ----- the good path -----


async def test_a_confirmed_write_updates_everything(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    assert (handle.status, handle.reused) == (WriteStatus.PENDING, False)
    assert await world.execute(handle) == Confirmed(replayed=False)
    row = await world.row(handle.write_id)
    assert (row.status, row.attempts, row.settled_at is not None) == (WriteStatus.CONFIRMED, 1, True)
    async with world.db.tx() as tx:
        ndr = await NdrRepo().get(tx, conv.tenant_ref, conv.ndr_id)
        shipment = await ShipmentRepo().get(tx, conv.tenant_ref, "FAKE000000")
        entries = await TimelineRepo().list_for_awb(tx, conv.tenant_ref, "FAKE000000")
    assert (ndr.tms_status, ndr.handled_by_us) == ("open", True)  # only the poller closes it (T32)
    assert shipment.last_status == "REATTEMPT_SCHEDULED"
    assert await world.events(conv) == ["WRITE_REQUESTED", "WRITE_ATTEMPT", "WRITE_CONFIRMED"]
    assert "New Lane" not in repr(entries)
    # a second execute only reports the stored result
    assert await world.execute(handle) == Confirmed(replayed=False)
    assert world.posts("reattempt") == 1
    # the safety-net job waits past the inline turn; its guard sees WRITING
    assert await world.jobs(JobKind.WRITE_SETTLED)
    await world.drain()
    assert world.settled == []
    await world.clock.sleep(91)
    await world.drain()
    assert world.settled == [(conv.id, handle.write_id)]


@pytest.mark.parametrize(
    ("action", "payload", "operation"),
    [
        (Action.ADDRESS, ADDRESS, "address"),
        (Action.PAYMENT_MODE, None, "payment-mode"),
        (Action.RTO, {"reason": RTO_REASON["not_ordered"]}, "rto"),
        (Action.OPT_OUT, None, "opt-out"),
    ],
)
@pytest.mark.parametrize("lost", [False, True])
async def test_every_action_confirms_or_reconciles(world, action, payload, operation, lost):
    conv = await world.conversation()
    handle = await world.request(conv, action, payload)
    if lost:  # every attempt is applied once, and no answer ever arrives
        world.fake.script.extend(["lost"] * 4)
    assert await world.execute(handle) == (Reconciled() if lost else Confirmed(False))
    assert world.fake.applied["FAKE000000", operation] == 1


# ----- lost responses -----


async def test_a_lost_response_settles_as_a_replay_with_one_effect(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.script.append("lost")
    assert await world.execute(handle) == Confirmed(replayed=True)
    await assert_one_booking(world)
    assert world.posts("reattempt") == 2
    assert (await world.events(conv))[-1] == "WRITE_REPLAYED"


async def test_four_lost_responses_settle_by_reading_the_shipment(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.script.extend(["lost"] * 4)
    assert await world.execute(handle) == Reconciled()
    await assert_one_booking(world)
    assert (world.posts("reattempt"), world.reads_of("FAKE000000")) == (4, 1)
    assert (await world.row(handle.write_id)).status == WriteStatus.RECONCILED
    assert (await world.events(conv))[-1] == "WRITE_RECONCILED"


async def test_a_wrong_slot_stays_pending_with_a_retry_at_one_minute(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.script.extend(["500"] * 4)
    world.fake.tenants[OWN].shipments["FAKE000000"] |= {
        "status": "REATTEMPT_SCHEDULED",
        "next_attempt": {"date": "2026-12-26", "slot": "evening"},
    }
    result = await world.execute(handle)
    row = await world.row(handle.write_id)
    assert result == Pending(row.first_attempt_at + timedelta(minutes=1))
    (job,) = await world.jobs(JobKind.WRITE_RETRY)
    assert (job["write_id"], job["due_at"]) == (handle.write_id, result.next_retry_at)
    await world.clock.sleep(61)
    await world.drain()
    assert (await world.row(handle.write_id)).status == WriteStatus.CONFIRMED
    assert world.settled == [(conv.id, handle.write_id)]  # due at once after a background settle
    await assert_one_booking(world)


async def test_the_retry_schedule_runs_out_and_the_write_fails(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.error_rate = 1.0
    assert isinstance(await world.execute(handle), Pending)
    first = (await world.row(handle.write_id)).first_attempt_at
    offsets = []
    for minutes in (1, 5, 15, 60):
        (job,) = await world.jobs(JobKind.WRITE_RETRY)
        offsets.append(job["due_at"] - first)
        await world.clock.sleep((first + timedelta(minutes=minutes) - world.clock.now()).total_seconds() + 1)
        await world.drain()
    assert offsets == [timedelta(minutes=m) for m in (1, 5, 15, 60)]
    row = await world.row(handle.write_id)
    assert (row.status, row.retry_round) == (WriteStatus.FAILED, 4)
    assert "writes_failed" in await world.alerts()
    assert (await world.events(conv))[-1] == "WRITE_FAILED"
    assert world.settled == [(conv.id, handle.write_id)]
    assert world.fake.applied["FAKE000000", "reattempt"] == 0
    assert await world.execute(handle) == Failed()
    # T6: the same payload gets a new row with the same key
    again = await world.request(conv)
    assert (again.reused, again.idempotency_key) == (False, handle.idempotency_key)
    assert again.write_id != handle.write_id


async def test_an_extra_attempt_before_the_retry_is_due_uses_no_round(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.error_rate = 1.0
    first = await world.execute(handle, seconds=1)
    for _ in range(5):  # a STOP plan asking again every few seconds
        assert await world.execute(handle, seconds=1) == first
    assert (await world.row(handle.write_id)).retry_round == 1
    assert len(await world.jobs(JobKind.WRITE_RETRY)) == 1


async def test_a_forgotten_key_does_not_double_book(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.script.extend(["lost"] + ["500"] * 3 + ["500"] * 4)  # applied; the inline read fails too
    assert isinstance(await world.execute(handle), Pending)
    world.fake.script.clear()
    world.fake.tenants[OWN].replays.clear()  # the TMS forgets the key
    await world.clock.sleep(31 * 60)
    posts = world.posts("reattempt")
    await world.drain()
    assert (await world.row(handle.write_id)).status == WriteStatus.RECONCILED
    assert world.posts("reattempt") == posts  # read first, and nothing was posted again
    await assert_one_booking(world)


async def test_an_old_write_that_cannot_be_read_is_not_retried_blind(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.error_rate = 1.0
    await world.execute(handle)
    posts = world.posts("reattempt")
    await world.clock.sleep(31 * 60)
    await world.drain()
    assert world.posts("reattempt") == posts
    assert (await world.row(handle.write_id)).status == WriteStatus.PENDING
    assert await world.jobs(JobKind.WRITE_RETRY)


async def test_429_waits_and_succeeds(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    world.fake.script.append("429")
    assert await world.execute(handle, seconds=100) == Confirmed(False)
    await assert_one_booking(world)


# ----- crashes (DEV-007) -----


async def test_a_crash_before_the_attempt_recovers(world):
    conv = await world.conversation()
    handle = await world.request(conv)  # the process dies here
    async with world.db.tx() as tx:  # column defaults use real time, not the test's
        await tx.execute("UPDATE write_action SET created_at = $1", world.clock.now())
    assert await world.writeback.recover() == 0  # not idle yet
    await world.clock.sleep(91)
    await world.maintenance.run_once()
    assert await world.writeback.recover() == 0  # it has a job now
    await world.drain()
    assert (await world.row(handle.write_id)).status == WriteStatus.CONFIRMED
    assert world.settled == [(conv.id, handle.write_id)]
    await assert_one_booking(world)


async def test_a_crash_after_sent_recovers_with_the_same_key(world, monkeypatch):
    conv = await world.conversation()
    handle = await world.request(conv)

    async def die(*args, **kwargs):
        raise SystemExit  # the process is gone after the TMS applied the write

    monkeypatch.setattr(world.writeback, "_settle", die)
    with pytest.raises(SystemExit):
        await world.execute(handle)
    monkeypatch.undo()
    assert (await world.row(handle.write_id)).status == WriteStatus.SENT
    await world.clock.sleep(91)
    await world.maintenance.run_once()
    await world.drain()
    row = await world.row(handle.write_id)
    assert (row.status, row.replayed, row.idempotency_key) == (
        WriteStatus.CONFIRMED,
        True,
        handle.idempotency_key,
    )
    assert world.posts("reattempt") == 2
    await assert_one_booking(world)


async def test_a_crash_leaves_eval_writes_alone(world):
    conv = await world.conversation(0, channel="eval", key=GRADER)
    await world.request(conv)
    async with world.db.tx() as tx:
        await tx.execute("UPDATE write_action SET created_at = $1", world.clock.now())
    await world.clock.sleep(600)
    assert await world.writeback.recover() == 0


# ----- rejections and the ledger -----


async def test_a_rejected_address_then_a_corrected_one(world):
    conv = await world.conversation()
    bad = await world.request(conv, Action.ADDRESS, ADDRESS | {"pincode": "999999"})
    assert await world.execute(bad) == Rejected("NOT_SERVICEABLE")
    good = await world.request(conv, Action.ADDRESS, ADDRESS)
    assert good.write_id != bad.write_id and good.idempotency_key != bad.idempotency_key
    assert await world.execute(good) == Confirmed(False)
    assert world.fake.applied["FAKE000000", "address"] == 1
    assert (await world.row(bad.write_id)).reject_code == "NOT_SERVICEABLE"


async def test_a_bad_date_raises_the_mismatch_alert(world):
    conv = await world.conversation()
    handle = await world.request(conv, payload={"date": "2027-01-20", "slot": "morning"})
    assert await world.execute(handle) == Rejected("BAD_DATE")
    assert "tms_validation_mismatch" in await world.alerts()


async def test_another_client_error_is_rejected_with_an_alert(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    del world.fake.tenants[OWN].shipments["FAKE000000"]
    assert await world.execute(handle) == Rejected("TMS_NOT_FOUND")
    assert "tms_write_client_error" in await world.alerts()


async def test_an_agent_and_a_desk_user_at_once_make_one_row(world):
    conv = await world.conversation()
    results = await asyncio.gather(
        world.request(conv),
        world.request(conv, source="human"),
        world.request(conv, payload=SLOT | {"slot": "evening"}, source="human"),
    )
    accepted = [r for r in results if not isinstance(r, Refused)]
    assert len({r.write_id for r in accepted}) == 1
    assert {r.reason for r in results if isinstance(r, Refused)} == {"DUPLICATE"}
    async with world.db.tx() as tx:
        assert len(await reads.list_writes(tx, conv.id)) == 1


async def test_booked_then_another_slot_is_refused_and_recorded(world):
    conv = await world.conversation()
    handle = await world.request(conv)
    await world.execute(handle)
    again = await world.request(conv)
    assert (again.write_id, again.reused, again.status) == (handle.write_id, True, WriteStatus.CONFIRMED)
    other = await world.request(conv, payload=SLOT | {"slot": "evening"}, source="human")
    assert other == Refused("ALREADY_BOOKED")
    assert (await world.events(conv))[-1] == "WRITE_REFUSED"


async def test_a_desk_rto_waits_for_a_pending_reattempt(world):  # SD-53
    conv = await world.conversation()
    booking = await world.request(conv)  # requested, not yet sent
    rto = {"reason": RTO_REASON["customer_cancel"]}
    assert await world.request(conv, Action.RTO, rto, source="human") == Refused("REATTEMPT_PENDING")
    assert (await world.events(conv))[-1] == "WRITE_REFUSED"
    await world.execute(booking)  # booked: the desk may now send the parcel back
    assert not isinstance(await world.request(conv, Action.RTO, rto, source="human"), Refused)


async def test_nothing_but_opt_out_after_rto_even_for_a_pending_write(world):
    conv = await world.conversation()
    booking = await world.request(conv)  # never sent, then an RTO goes through first
    rto = await world.request(conv, Action.RTO, {"reason": RTO_REASON["customer_cancel"]})
    assert await world.execute(rto) == Confirmed(False)
    assert await world.execute(booking) == Rejected("AFTER_RTO")
    assert world.posts("reattempt") == 0
    assert await world.request(conv, Action.ADDRESS, ADDRESS) == Refused("AFTER_RTO")
    opt_out = await world.request(conv, Action.OPT_OUT, None)
    assert await world.execute(opt_out) == Confirmed(False)
    assert world.fake.tenants[OWN].shipments["FAKE000000"]["status"] == "RTO_CONFIRMED"


# ----- eval -----


async def test_an_eval_write_uses_the_graders_key_and_has_no_background_retry(world):
    conv = await world.conversation(0, channel="eval", key=GRADER)
    handle = await world.request(conv)
    world.fake.error_rate = 1.0
    assert await world.execute(handle) == Pending(None)
    row = await world.row(handle.write_id)
    assert (row.status, row.key_ref, row.next_retry_at) == (WriteStatus.PENDING, "eval", None)
    assert await world.jobs(JobKind.WRITE_RETRY) == []
    world.eval_keys.release(conv.id)  # a restart
    posts = world.posts("reattempt")
    assert await world.execute(handle) == Pending(None)
    assert world.posts("reattempt") == posts


# ----- soak -----


async def test_faults_at_random_never_double_book(world):
    """30 writes at 25% errors and 15% lost responses, then drain the retries."""
    world.fake.error_rate, world.fake.lost_rate = 0.25, 0.15
    pairs = []
    for i in range(30):
        conv = await world.conversation(i)
        handle = await world.request(conv)
        await world.execute(handle)
        pairs.append((i, conv, handle))
    for _ in range(12):
        await world.clock.sleep(10 * 60)
        await world.drain()
    final = {"WRITE_CONFIRMED", "WRITE_REPLAYED", "WRITE_RECONCILED", "WRITE_FAILED"}
    for i, conv, handle in pairs:
        row = await world.row(handle.write_id)
        events = await world.events(conv)
        assert world.fake.applied[f"FAKE{i:06d}", "reattempt"] <= 1
        assert row.status in (WriteStatus.CONFIRMED, WriteStatus.RECONCILED, WriteStatus.FAILED)
        assert events[0] == "WRITE_REQUESTED" and events[-1] in final
        if row.status != WriteStatus.FAILED:
            assert world.fake.applied[f"FAKE{i:06d}", "reattempt"] == 1
