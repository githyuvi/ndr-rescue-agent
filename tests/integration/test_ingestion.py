"""The poller and the worker on PostgreSQL, against the fake TMS over real HTTP."""
# ruff: noqa: F401, F811  (fixtures are imported by name from virtual_time)

import asyncio
from collections import Counter
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from app import worker as worker_module
from app.api.tms_webhook import tms_webhook_router
from app.config import Settings
from app.core.enums import AlertKind, State
from app.core.ids import new_ulid, tenant_ref_for
from app.core.records import NewOutbound
from app.db.repos.messages import MessageRepo
from app.domain.brands import seed_brands
from app.jobs.handlers import stale_send_sweep
from app.jobs.monitor import WorkerMonitor
from app.llm.registry import DEEPSEEK_FLASH
from app.llm.types import ProviderResult
from app.recorder.recorder import Recorder
from app.tms.client import make_http_client
from app.tms.errors import TmsUnavailable

from .fake_tms import FakeTms
from .virtual_time import clock, db

OWN = "fake-own-key-for-tests"
KEY = "A" * 43 + "="
TENANT = tenant_ref_for(SecretStr(OWN))


class NoModel:
    spec = DEEPSEEK_FLASH
    name, model = "scripted", "scripted-1"

    async def complete_json(self, **_) -> ProviderResult:
        raise AssertionError("first contact needs no model")


class World:
    def __init__(self, db, clock, fake, settings, http) -> None:
        self.db, self.clock, self.fake = db, clock, fake
        self.settings, self.http = settings, http
        self.tenant = fake.tenants[OWN]
        self.recorder = Recorder()
        self._workers = []

    def worker(self):
        built = worker_module.build(self.settings, self.db, self.http, self.clock, NoModel())
        self._workers.append(built)
        return built

    def seed(self, count: int, first: int = 100) -> None:
        for number in range(first, first + count):
            self.add(number)

    def add(self, number: int) -> None:
        self.tenant.add(awb(number), self.fake._now())

    def close_in_tms(self, number: int) -> None:
        self.tenant.ndrs[awb(number)]["status"] = "closed"

    async def rows(self, sql: str, *args):
        async with self.db.tx() as tx:
            return await tx.fetch(sql, *args)

    async def value(self, sql: str, *args):
        async with self.db.tx() as tx:
            return await tx.fetchval(sql, *args)

    async def state(self):
        return (await self.rows("SELECT * FROM poll_state"))[0]

    async def stored(self, number: int):
        rows = await self.rows("SELECT * FROM ndr_event WHERE ndr_id = $1", "NDR" + awb(number))
        return rows[0] if rows else None

    async def alerts(self) -> set[str]:
        return {r["kind"] for r in await self.rows("SELECT kind FROM alert WHERE cleared_at IS NULL")}

    def reads(self) -> int:
        return sum(1 for _, path in self.fake.requests if path == "/v1/ndr")

    async def full_cycle(self, poller) -> None:
        for _ in range(100):
            await poller.sweep_step()
            if (await self.state())["sweep_page"] == 1:
                return
        raise AssertionError("the sweep did not finish")

    async def close(self) -> None:
        for built in self._workers:
            if built.poller is not None:
                await built.poller.close()


def awb(number: int) -> str:
    return f"FAKE{number:06d}"


@pytest.fixture
async def world(db, clock):
    fake = FakeTms(clock)
    await fake.start()
    fake.add_tenant(OWN, shipments=0)
    await seed_brands(db)
    settings = Settings(
        tms_api_key=SecretStr(OWN),
        tms_base_url=fake.url,
        pii_encryption_key=SecretStr(KEY),
        _env_file=None,
    )
    async with make_http_client(fake.url) as http:
        built = World(db, clock, fake, settings, http)
        yield built
        await built.close()
    await fake.stop()


async def test_baseline_of_2000_then_a_new_ndr_and_the_request_budget(world):
    world.seed(2000, first=1)
    poller = world.worker().poller
    await poller.step()

    assert await world.value("SELECT count(*) FROM ndr_event WHERE NOT is_new") == 2000
    assert await world.value("SELECT count(*) FROM conversation WHERE state = 'NEW'") == 2000
    assert await world.value("SELECT count(*) FROM job WHERE kind = 'first_contact' AND priority = 4") == 2000
    state = await world.state()
    assert state["baseline_completed_at"] is not None
    assert (state["id_prefix"], state["cursor_seq"], state["cursor_page"]) == ("NDRFAKE", 2000, 40)

    world.add(2001)
    world.fake.requests.clear()
    started = world.clock.now()
    minutes: Counter = Counter()
    cycles, last_page = [], 1
    while world.clock.now() - started < timedelta(minutes=31):
        before, reads = world.clock.now(), world.reads()
        delay = await poller.step()
        minutes[before.replace(second=0, microsecond=0)] += world.reads() - reads
        page = (await world.state())["sweep_page"]
        if page == 1 and last_page != 1:
            cycles.append(world.clock.now() - started)
        last_page = page
        await world.clock.sleep(max(delay, 1.0))

    row = await world.stored(2001)
    assert row["is_new"]
    job = await world.rows(
        "SELECT j.priority FROM job j JOIN conversation c ON c.id = j.conversation_id WHERE c.ndr_id = $1",
        row["ndr_id"],
    )
    assert [r["priority"] for r in job] == [2]
    assert max(minutes.values()) <= 20
    assert world.fake.statuses[429] == 0
    assert timedelta(minutes=13) <= cycles[0] <= timedelta(minutes=17)
    assert await world.alerts() == set()


async def test_restart_reads_two_pages_from_the_cursor_and_no_full_sweep(world):
    world.seed(120)
    first = world.worker().poller
    await first.step()
    await first.close()

    world.fake.requests.clear()
    second = world.worker().poller
    await second.step()
    assert world.reads() == 2
    state = await world.state()
    assert not state["force_full_sweep"] and state["cursor_page"] == 3


async def test_pages_that_shift_far_back_lose_no_ndr(world):
    world.seed(300)
    poller = world.worker().poller
    await poller.step()
    for number in range(100, 250):
        world.close_in_tms(number)
    world.add(400)
    report = await poller.cursor_tick()
    assert report.new_ndrs == 1 and not report.order_violation
    assert await world.stored(400) is not None
    assert (await world.state())["cursor_page"] == 4


async def test_a_low_id_in_the_middle_is_found_and_the_cursor_earns_trust_again(world):
    world.seed(120)
    poller = world.worker().poller
    await poller.step()
    world.tenant.insert(awb(50), world.fake._now(), 60)

    report = await poller.cursor_tick()
    assert report.order_violation
    assert await world.stored(50) is not None
    assert AlertKind.FEED_ORDER_VIOLATION in await world.alerts()
    assert not (await world.state())["cursor_trusted"]

    for cycle in range(3):
        assert AlertKind.FEED_ORDER_VIOLATION in await world.alerts(), cycle
        await world.clock.sleep(60)
        await world.full_cycle(poller)
    state = await world.state()
    assert state["cursor_trusted"] and not state["force_full_sweep"]
    assert await world.alerts() == set()


async def test_an_id_the_cursor_cannot_see_forces_a_full_sweep(world):
    world.seed(160)
    poller = world.worker().poller
    await poller.step()
    world.tenant.insert(awb(50), world.fake._now(), 5)

    report = await poller.cursor_tick()
    assert report.count_mismatch and not report.order_violation
    assert await world.stored(50) is None
    assert (await world.state())["force_full_sweep"]
    await world.full_cycle(poller)
    assert await world.stored(50) is not None


async def test_an_id_of_another_pattern_is_stored_like_any_other(world):
    world.seed(10)
    poller = world.worker().poller
    await poller.step()
    world.tenant.add("ODD-1", world.fake._now())
    report = await poller.cursor_tick()
    assert report.new_ndrs == 1 and not report.order_violation
    [row] = await world.rows("SELECT * FROM ndr_event WHERE awb = 'ODD-1'")
    assert row["is_new"] and row["ndr_seq"] is None
    assert await world.value("SELECT count(*) FROM job WHERE kind = 'first_contact' AND priority = 2") == 1

    world.tenant.add("ODD-2", world.fake._now())
    assert (await poller.cursor_tick()).new_ndrs == 1
    await world.full_cycle(poller)
    assert await world.alerts() == set()


def spoil(world, number: int, **changes) -> dict:
    """A feed record as the TMS might send it. A value of None removes the field."""
    record = world.tenant.ndrs[awb(number)]
    for name, value in changes.items():
        holder = record["customer"] if name in ("phone", "name", "preferred_language") else record
        if value is None:
            del holder[name]
        else:
            holder[name] = value
    return record


async def test_a_page_of_odd_records_stores_the_usable_and_parks_the_rest(world, caplog):
    world.seed(9)
    spoil(world, 100, reason_code="CUSTOMER_UNAVAILABLE", preferred_language="Klingon")
    spoil(world, 101, reason_code="9000000000 at home?")
    spoil(world, 102, reason_code=None)
    spoil(world, 103, phone=None)
    spoil(world, 104, phone="12345")
    spoil(world, 105, ndr_id=None)
    spoil(world, 106, attempt_no=2**40)  # fits the model, not the column
    spoil(world, 107, brand="nul \x00")
    worker = world.worker()
    await worker.poller.step()

    stored = await world.rows("SELECT ndr_id, reason_code FROM ndr_event ORDER BY ndr_id")
    assert [(r["ndr_id"], r["reason_code"]) for r in stored] == [
        ("NDR" + awb(100), "CUSTOMER_UNAVAILABLE"),
        ("NDR" + awb(101), "9000000000 at home?"),
        ("NDR" + awb(102), ""),
        ("NDR" + awb(108), "CUSTOMER_NOT_REACHABLE"),
    ]
    told = await world.rows("SELECT details->>'reason_code' AS code FROM timeline_event ORDER BY ndr_id")
    assert [r["code"] for r in told] == ["UNKNOWN"] * 3 + ["CUSTOMER_NOT_REACHABLE"]
    parked = await world.rows("SELECT * FROM feed_item_parked ORDER BY ndr_id NULLS LAST")
    assert [(r["ndr_id"], r["reason"]) for r in parked] == [
        ("NDR" + awb(103), "customer.phone"),
        ("NDR" + awb(104), "customer.phone"),
        ("NDR" + awb(106), "store_failed"),
        ("NDR" + awb(107), "text"),
        (None, "ndr_id"),
    ]
    # nothing of a refused record is left behind
    assert await world.value("SELECT count(*) FROM shipment") == 4
    assert await world.value("SELECT count(*) FROM conversation") == 4
    [alert] = await world.rows("SELECT * FROM alert WHERE cleared_at IS NULL")
    ids = ["NDR" + awb(n) for n in (103, 104, 106, 107)]
    assert alert["kind"] == AlertKind.FEED_ITEMS_PARKED
    assert alert["detail"] == {"count": 5, "ndr_ids": ids}
    assert "12345" not in caplog.text


async def test_the_same_bad_records_again_are_no_new_event_and_no_mismatch(world):
    world.seed(5)
    spoil(world, 102, phone="12345")
    spoil(world, 103, ndr_id=None)
    first = world.worker().poller
    await first.step()
    await first.close()
    since = await world.value("SELECT raised_at FROM alert")

    poller = world.worker().poller  # a restart remembers nothing in memory
    for _ in range(3):
        await world.clock.sleep(60)
        report = await poller.cursor_tick()
        assert (report.new_ndrs, report.order_violation, report.count_mismatch) == (0, False, False)
    assert await world.value("SELECT count(*) FROM feed_item_parked") == 2
    assert await world.value("SELECT raised_at FROM alert") == since
    assert await world.alerts() == {AlertKind.FEED_ITEMS_PARKED}


async def test_a_parked_record_is_stored_once_it_is_repaired(world):
    world.seed(3)
    spoil(world, 101, phone="12345")
    worker = world.worker()
    await worker.poller.step()
    assert await world.stored(101) is None

    spoil(world, 101, phone="9000000001")
    await world.clock.sleep(60)
    await worker.poller.cursor_tick()
    assert (await world.stored(101))["is_new"]
    assert await world.value("SELECT count(*) FROM feed_item_parked") == 0
    assert await world.alerts() == set()
    while await worker.runner.run_one():
        pass
    assert await world.value("SELECT count(*) FROM message WHERE kind = 'opener'") == 3


async def test_the_alert_ends_when_the_bad_record_has_left_the_feed(world):
    world.seed(3)
    spoil(world, 101, phone="12345")
    poller = world.worker().poller
    await poller.step()
    world.close_in_tms(101)
    await world.full_cycle(poller)
    assert await world.alerts() == {AlertKind.FEED_ITEMS_PARKED}
    await world.clock.sleep(46 * 60)
    await world.full_cycle(poller)
    assert await world.alerts() == set()


async def test_a_stored_ndr_that_turns_bad_stays_open(world):
    world.seed(3)
    poller = world.worker().poller
    await poller.step()
    spoil(world, 101, phone="12345")
    spoil(world, 102, attempt_no="two")
    await world.clock.sleep(60)
    world.close_in_tms(100)
    await world.full_cycle(poller)
    assert [(await world.stored(n))["tms_status"] for n in (100, 101, 102)] == ["closed", "open", "open"]
    assert await world.value("SELECT count(*) FROM feed_item_parked") == 0


async def test_closure_is_confirmed_by_lookup_and_a_moved_ndr_stays_open(world):
    world.seed(120)
    poller = world.worker().poller
    await poller.step()
    await world.clock.sleep(60)
    world.close_in_tms(110)

    await poller.sweep_step()  # page 1
    world.tenant.move(awb(170), 0)  # from a page not yet read to one already read
    await world.full_cycle(poller)

    assert (await world.stored(110))["tms_status"] == "closed"
    assert (await world.stored(170))["tms_status"] == "open"
    jobs = await world.rows(
        "SELECT c.ndr_id FROM job j JOIN conversation c ON c.id = j.conversation_id "
        "WHERE j.kind = 'ndr_closed'"
    )
    assert [r["ndr_id"] for r in jobs] == ["NDR" + awb(110)]


async def test_one_of_two_workers_polls_and_the_other_takes_over(world):
    world.seed(10)
    first, second = world.worker().poller, world.worker().poller
    await first.step()
    reads = world.reads()
    assert await second.step() == 15.0
    assert world.reads() == reads and first.holding and not second.holding

    pid = first._connection.get_server_pid()
    await world.rows("SELECT pg_terminate_backend($1)", pid)
    for _ in range(50):
        await second.step()
        if second.holding:
            break
        await asyncio.sleep(0.1)
    assert second.holding and world.reads() > reads
    assert await first.step() == 15.0 and not first.holding


async def test_a_rejected_key_alerts_and_backs_off(world):
    world.seed(1)
    poller = world.worker().poller
    ndrs = world.fake.tenants.pop(OWN)
    assert await poller.step() == 300.0
    assert AlertKind.TMS_AUTH_FAILED in await world.alerts()
    world.fake.tenants[OWN] = ndrs
    await world.clock.sleep(300)
    await poller.step()
    assert AlertKind.TMS_AUTH_FAILED not in await world.alerts()


async def test_webhook_hints_lead_to_one_tick(world):
    world.seed(10)
    poller = world.worker().poller
    await poller.step()
    await poller.step()  # the first sweep page
    await world.clock.sleep(6)
    app = FastAPI()
    app.include_router(tms_webhook_router(world.db, world.recorder))
    poller._wake.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        for _ in range(10):
            assert (await http.post("/api/tms/webhook", json={"type": "ndr.created"})).status_code == 202
    await asyncio.wait_for(poller._wake.wait(), 5)
    await asyncio.sleep(0.2)  # the rest of the notifications
    reads = world.reads()
    await poller.step()
    assert world.reads() == reads + 1
    await world.clock.sleep(6)
    await poller.step()
    assert world.reads() == reads + 1


async def test_the_worker_opens_the_conversations_it_ingests(world):
    world.seed(3)
    worker = world.worker()
    await worker.poller.step()
    while await worker.runner.run_one():
        pass
    assert await world.value("SELECT count(*) FROM conversation WHERE state = $1", State.OPENED) == 3
    assert await world.value("SELECT count(*) FROM message WHERE kind = 'opener'") == 3
    assert await world.value("SELECT count(*) FROM job WHERE kind = 'reminder'") == 3


async def test_the_worker_runs_until_stopped(world):
    world.seed(3)
    worker = world.worker()
    stop = asyncio.Event()
    task = asyncio.create_task(worker_module.run(worker, world.db, stop))
    for _ in range(100):
        if await world.value("SELECT count(*) FROM message WHERE kind = 'opener'") == 3:
            break
        await asyncio.sleep(0.1)
    assert await world.value("SELECT count(*) FROM process_heartbeat WHERE role = 'worker'") == 1
    assert await world.value("SELECT count(*) FROM message WHERE kind = 'opener'") == 3
    stop.set()
    await asyncio.wait_for(task, 10)


async def test_worker_stale_is_raised_and_cleared(world):
    monitor = WorkerMonitor(world.db, world.recorder, world.clock)
    await monitor.check()
    assert await world.alerts() == set()
    await world.clock.sleep(61)
    await monitor.check()
    assert await world.alerts() == {AlertKind.WORKER_STALE}

    heartbeat = world.worker().heartbeat
    await heartbeat.beat("worker", world.clock.now())
    await monitor.check()
    assert await world.alerts() == set()
    await world.clock.sleep(61)
    await monitor.check()
    assert await world.alerts() == {AlertKind.WORKER_STALE}


async def test_a_message_that_never_sends_is_given_up(world):
    world.seed(1)
    worker = world.worker()
    await worker.poller.step()
    conversation_id = await world.value("SELECT id FROM conversation")
    message_id = new_ulid()
    async with world.db.tx() as tx:
        await MessageRepo().insert_outbound(
            tx,
            NewOutbound(
                id=message_id,
                conversation_id=conversation_id,
                channel="webchat",
                author="agent",
                kind="reply",
                text="hello",
            ),
        )
        await tx.execute("UPDATE message SET created_at = now() - interval '2 minutes'")
    queue = worker.runner._queue
    sweep = stale_send_sweep(world.db, queue, world.clock, recorder=world.recorder)

    for _ in range(3):
        await sweep()
        killed = await world.rows(
            "UPDATE job SET status = 'dead' WHERE kind = 'send_message' AND status = 'queued' RETURNING id"
        )
        assert len(killed) == 1
    await sweep()
    assert await world.value("SELECT delivery FROM message WHERE id = $1", message_id) == "failed"
    assert await world.value("SELECT count(*) FROM job WHERE kind = 'send_message'") == 3


async def test_a_sweep_that_keeps_failing_does_not_stop_the_cursor_poll(world):
    world.seed(10)
    poller = world.worker().poller
    await poller.step()

    async def fail():
        raise TmsUnavailable("the TMS did not answer")

    poller.sweep_step = fail
    world.add(200)
    for _ in range(20):  # five minutes of 15 s steps
        await world.clock.sleep(max(await poller.step(), 1.0))
        if await world.stored(200) is not None:
            break
    assert await world.stored(200) is not None
