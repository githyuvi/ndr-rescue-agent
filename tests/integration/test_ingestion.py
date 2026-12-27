"""The poller and the worker on PostgreSQL, against the fake TMS over real HTTP (LLD 03 §6)."""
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

    async def run(self, poller, minutes: float) -> None:
        end = self.clock.now() + timedelta(minutes=minutes)
        while self.clock.now() < end:
            await self.clock.sleep(max(await poller.step(), 0.05))

    async def until(self, poller, done, limit: float = 60) -> None:
        """Steps until ``done(state)``. A step that has nothing to do waits, as the worker does."""
        end = self.clock.now() + timedelta(minutes=limit)
        while not done(await self.state() if await self.value("SELECT count(*) FROM poll_state") else None):
            assert self.clock.now() < end, "it did not happen"
            await self.clock.sleep(max(await poller.step(), 0.05))

    async def load(self, poller) -> None:
        await self.until(poller, lambda s: s is not None and s["load_completed_at"] is not None)

    async def loaded(self, count: int):
        """A worker that has loaded a feed of this many NDRs."""
        self.seed(count)
        worker = self.worker()
        await self.load(worker.poller)
        return worker

    async def sweeps(self, poller, count: int = 1) -> None:
        """Until this many more sweeps have ended."""
        target = (await self.state())["sweep_id"] + count
        await self.until(poller, lambda s: s["sweep_id"] >= target and s["next_page"] is None, 60 * count)

    async def statuses(self, *numbers: int) -> list[str]:
        return [(await self.stored(n))["tms_status"] for n in numbers]

    async def closed_jobs(self) -> list[str]:
        rows = await self.rows(
            "SELECT c.ndr_id FROM job j JOIN conversation c ON c.id = j.conversation_id "
            "WHERE j.kind = 'ndr_closed' ORDER BY c.ndr_id"
        )
        return [r["ndr_id"] for r in rows]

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


# ------------------------------------------------------------------- first load and tail poll


async def test_a_first_load_of_2000_and_the_request_budget(world):
    world.seed(2000, first=1)
    poller = world.worker().poller
    await world.until(poller, lambda s: s is not None and s["next_page"] == 20)
    world.add(2001)  # arrives while the load runs
    await world.load(poller)
    assert await world.value("SELECT count(*) FROM ndr_event WHERE NOT is_new") == 2000
    assert await world.value("SELECT count(*) FROM job WHERE kind = 'first_contact' AND priority = 4") == 2000
    assert await world.value("SELECT count(*) FROM conversation WHERE state = 'NEW'") == 2001
    assert (await world.stored(2001))["is_new"]

    world.add(2002)
    await world.run(poller, 1.1)
    row = await world.stored(2002)
    assert row["is_new"]
    [job] = await world.rows(
        "SELECT j.priority FROM job j JOIN conversation c ON c.id = j.conversation_id WHERE c.ndr_id = $1",
        row["ndr_id"],
    )
    assert job["priority"] == 2

    world.fake.requests.clear()
    await world.run(poller, 60)
    assert world.reads() / 60 < 5
    assert max(world.fake.per_minute.values()) <= 21  # P2 up to 12, and a tail poll may come on top
    assert world.fake.statuses[429] == 0
    assert await world.alerts() == set()


async def test_a_load_goes_on_after_a_restart(world):
    world.seed(500)
    first = world.worker().poller
    await world.until(first, lambda s: s is not None and s["next_page"] == 4)
    await first.close()
    asked = []
    world.fake.fail = lambda path, query: asked.append(query.get("page")) if path == "/v1/ndr" else None
    second = world.worker().poller
    await world.load(second)
    assert await world.value("SELECT count(*) FROM ndr_event") == 500
    assert (await world.state())["sweep_id"] == 1
    assert not {"5", "6", "7", "8", "9"} & set(asked)


async def test_the_rows_of_the_earlier_poller_are_taken_over(world):
    world.seed(120)
    old = world.worker().poller
    await world.load(old)
    await old.close()
    await world.rows("DELETE FROM poll_state")
    await world.rows("UPDATE ndr_event SET feed_sweep_id = 0")
    world.close_in_tms(110)  # while neither was running
    world.close_in_tms(111)

    await world.load(world.worker().poller)
    assert await world.statuses(110, 111, 112) == ["closed", "closed", "open"]
    assert await world.value("SELECT count(*) FROM conversation") == 120
    assert await world.closed_jobs() == ["NDR" + awb(110), "NDR" + awb(111)]


async def test_a_restart_loads_nothing_again_and_reads_the_end_of_the_closed_list(world):
    first = (await world.loaded(120)).poller
    await first.close()
    world.fake.requests.clear()
    second = world.worker().poller
    await world.run(second, 2)
    # two tail polls, the closed check, the last closed page and once more forward
    assert world.reads() <= 6
    state = await world.state()
    assert (state["sweep_id"], state["catchup_since"]) == (1, None)


async def test_new_ndrs_are_found_while_the_total_stays_the_same_or_shrinks(world):
    poller = (await world.loaded(120)).poller
    world.close_in_tms(219)
    world.add(300)  # 120 open as before
    await world.run(poller, 1.1)
    assert (await world.stored(300))["is_new"]
    for number in range(100, 180):
        world.close_in_tms(number)
    world.add(301)  # the list lost two pages
    await world.run(poller, 1.1)
    assert (await world.stored(301))["is_new"]
    for number in range(400, 530):
        world.add(number)  # and gained three
    await world.run(poller, 1.1)
    assert await world.value("SELECT count(*) FROM ndr_event WHERE is_new") == 132
    assert await world.alerts() == set()


async def test_the_very_first_ndr_after_an_empty_feed(world):
    poller = world.worker().poller
    await world.load(poller)
    assert await world.value("SELECT count(*) FROM ndr_event") == 0
    world.add(1)
    await world.run(poller, 1.1)
    assert (await world.stored(1))["is_new"]


# ----------------------------------------------------------------------------------------- sweep


async def test_a_sweep_closes_what_has_left_the_feed(world):
    poller = (await world.loaded(160)).poller
    await world.rows("UPDATE conversation SET state = 'CLOSED' WHERE ndr_id = $1", "NDR" + awb(130))
    for number in range(110, 140):
        world.close_in_tms(number)
    await world.sweeps(poller)
    assert set(await world.statuses(*range(110, 140))) == {"closed"}
    assert await world.value("SELECT count(*) FROM ndr_event WHERE tms_status = 'open'") == 130
    assert len(await world.closed_jobs()) == 29  # the finished conversation needs none
    row = await world.stored(110)
    assert row["closed_seen_at"] is not None
    assert await world.alerts() == set()

    asked = world.reads()
    await world.run(poller, 14)  # nothing more has closed: only the tail and the closed total
    assert world.reads() - asked <= 14 + 4


async def test_an_empty_answer_closes_nothing(world):
    poller = (await world.loaded(160)).poller
    world.fake.empty = True
    await world.sweeps(poller)
    assert await world.value("SELECT count(*) FROM ndr_event WHERE tms_status = 'open'") == 160
    assert AlertKind.FEED_CLOSURES_HELD in await world.alerts()
    assert (await world.state())["sweep_lookups"] == 20

    world.fake.empty = False
    world.close_in_tms(120)
    await world.sweeps(poller, 2)
    assert await world.statuses(120, 121) == ["closed", "open"]
    assert await world.value("SELECT count(*) FROM ndr_event WHERE tms_status = 'open'") == 159
    assert await world.alerts() == set()


async def test_an_insert_in_the_middle_of_a_sweep_closes_nothing_open(world):
    poller = (await world.loaded(200)).poller
    world.close_in_tms(110)
    await world.until(poller, lambda s: s["sweep_id"] == 2 and s["next_page"] == 2)
    # one new NDR on page 1 pushes the last of page 2 onto page 3, which is already read
    world.tenant.insert(awb(50), world.fake._now(), 5)
    world.close_in_tms(290)  # was read already: the closed total alone would allow two closures
    pushed = next(a for i, a in enumerate(a for a, n in world.tenant.ndrs.items() if n["status"] == "open")
                  if i == 100)  # fmt: skip
    await world.until(poller, lambda s: s["next_page"] is None)
    assert await world.stored(50) is not None
    [row] = await world.rows("SELECT tms_status FROM ndr_event WHERE awb = $1", pushed)
    assert row["tms_status"] == "open"
    assert await world.statuses(110) == ["closed"]
    assert AlertKind.FEED_ORDER_VIOLATION in await world.alerts()
    await world.sweeps(poller, 2)
    assert await world.value("SELECT count(*) FROM ndr_event WHERE tms_status = 'open'") == 199
    assert await world.alerts() == set()


async def test_a_reordered_feed_closes_nothing_open(world):
    poller = (await world.loaded(200)).poller
    world.close_in_tms(110)
    await world.until(poller, lambda s: s["sweep_id"] == 2 and s["next_page"] == 2)
    for number in (120, 121, 122):
        world.tenant.move(awb(number), 199)  # from a page not yet read to one already read
    await world.until(poller, lambda s: s["next_page"] is None)
    assert await world.statuses(110, 120, 121, 122) == ["closed", "open", "open", "open"]


async def test_a_page_that_keeps_failing_ends_the_sweep_and_closes_nothing(world):
    poller = (await world.loaded(200)).poller
    world.close_in_tms(110)
    world.fake.fail = lambda path, query: query.get("status") == "open" and query.get("page") == "2"
    await world.until(poller, lambda s: s["sweep_id"] == 2 and s["next_page"] == 2)
    for number in range(210, 270):
        world.close_in_tms(number)  # were read already: the closed total alone would allow page 2
    await world.until(poller, lambda s: s["next_page"] is None)
    assert AlertKind.FEED_READ_FAILING in await world.alerts()
    assert await world.statuses(110, 111, 160, 200) == ["open"] * 4
    world.add(400)
    await world.run(poller, 1.1)
    assert (await world.stored(400))["is_new"]  # the tail poll goes on

    world.fake.fail = lambda path, query: False
    await world.sweeps(poller)
    assert await world.statuses(110, 111, 160, 200, 210) == ["closed", "open", "open", "open", "closed"]
    assert await world.alerts() == set()


async def test_no_slot_is_not_a_failed_read(world):
    poller = (await world.loaded(200)).poller
    world.close_in_tms(110)
    await world.until(poller, lambda s: s["sweep_id"] == 2)
    for _ in range(8):  # other calls on the key use up every minute
        await world.rows(
            "INSERT INTO rate_window (key_label, window_start, used) "
            "SELECT key_label, date_trunc('minute', now()), 20 FROM rate_window LIMIT 1 "
            "ON CONFLICT (key_label, window_start) DO UPDATE SET used = 20"
        )
        await world.run(poller, 1)
    assert AlertKind.FEED_READ_FAILING not in await world.alerts()
    assert (await world.state())["sweep_id"] == 2
    await world.until(poller, lambda s: s["next_page"] is None)
    assert await world.statuses(110, 111) == ["closed", "open"]


async def test_an_ndr_that_is_open_again_is_opened_here_too(world):
    poller = (await world.loaded(120)).poller
    world.close_in_tms(110)
    await world.sweeps(poller)
    assert await world.statuses(110) == ["closed"]
    world.tenant.ndrs[awb(110)]["status"] = "open"
    await world.sweeps(poller)
    row = await world.stored(110)
    assert (row["tms_status"], row["closed_seen_at"]) == ("open", None)
    assert AlertKind.NDR_REOPENED in await world.alerts()
    assert await world.value("SELECT count(*) FROM conversation") == 120
    await world.sweeps(poller)
    assert await world.alerts() == set()


async def test_an_ndr_that_only_the_eval_hooks_stored(world):
    """It is no anchor for the tail poll, is never judged, and is taken over when the feed shows it."""
    worker = await world.loaded(60)
    world.add(300)
    world.add(301)
    # as the hooks leave them: stored without a mark. 301 has its own eval conversation.
    donor = "SELECT * FROM ndr_event WHERE ndr_id = '" + "NDR" + awb(100) + "'"
    for number in (301, 900):
        await world.rows("INSERT INTO shipment (tenant_ref, awb) VALUES ($1, $2)", TENANT, awb(number))
        await world.rows(
            "INSERT INTO ndr_event SELECT (jsonb_populate_record(NULL::ndr_event, to_jsonb(d) || $1)).* "
            f"FROM ({donor}) d",
            {"ndr_id": "NDR" + awb(number), "awb": awb(number), "feed_sweep_id": None},
        )
    await world.rows(
        "INSERT INTO conversation (id, tenant_ref, ndr_id, channel, flow, state) "
        "VALUES ($1, $2, $3, 'eval', 'reattempt', 'OPENED')",
        new_ulid(), TENANT, "NDR" + awb(301),
    )  # fmt: skip
    await world.run(worker.poller, 1.1)
    assert (await world.stored(300))["is_new"]
    assert (await world.stored(301))["feed_sweep_id"] is not None
    assert await world.value(
        "SELECT count(*) FROM conversation WHERE ndr_id = $1", "NDR" + awb(301)
    ) == 1  # fmt: skip
    world.close_in_tms(110)
    await world.sweeps(worker.poller)
    assert await world.statuses(110, 900) == ["closed", "open"]


async def test_a_late_write_of_a_stalled_poller_changes_nothing(world):
    poller = (await world.loaded(120)).poller
    world.close_in_tms(110)
    await world.until(poller, lambda s: s["sweep_id"] == 2 and s["next_page"] == 1)
    store, now = poller._store, world.clock.now()
    before = dict(await world.state())
    assert await store.save_sweep_page(2, 2, [], now) is None
    assert await store.save_sweep_page(1, 1, [], now) is None
    assert not await store.finish_sweep(2, close=["NDR" + awb(120)], believed=True, at=now)
    assert not await store.save_lookup(2, "NDR" + awb(120), closed=True, at=now)
    assert not await store.doubt(2, unseen=1, closed_since=0)
    assert not await store.abort_sweep(2, 2, now)
    assert not await store.start_sweep(after=2, open_total=1, first_page=1, closed_total=0, at=now)
    assert dict(await world.state()) == before
    assert await world.statuses(120) == ["open"] and await world.alerts() == set()


# -------------------------------------------------------------------------------------- catch-up


@pytest.mark.parametrize("how", ["the worker is down", "the TMS is down", "the closed list is long"])
async def test_ndrs_that_open_and_close_while_we_do_not_look(world, how):
    world.seed(260)
    if how == "the closed list is long":
        for number in range(100, 230):
            world.close_in_tms(number)
    worker = world.worker()
    await world.load(worker.poller)
    await world.run(worker.poller, 2)
    if how == "the TMS is down":
        world.fake.error_rate = 1.0
    else:
        await worker.poller.close()
    await world.clock.sleep(3600)
    for number in range(500, 620):
        world.add(number)
    for number in [*range(500, 590), 250]:
        world.close_in_tms(number)
    if how == "the TMS is down":
        for _ in range(12):
            await world.clock.sleep(max(await worker.poller.step(), 0.05))
        assert AlertKind.FEED_READ_FAILING in await world.alerts()
        world.fake.error_rate = 0.0
    else:
        await world.clock.sleep(3600)
        worker = world.worker()
    await world.run(worker.poller, 12)

    assert set(await world.statuses(*range(500, 590))) == {"closed"}
    assert set(await world.statuses(*range(590, 620))) == {"open"}
    assert (await world.state())["catchup_since"] is None
    told = await world.rows("SELECT type FROM timeline_event WHERE ndr_id = $1 ORDER BY id", "NDR" + awb(500))
    assert [r["type"] for r in told] == ["NDR_INGESTED", "NDR_CLOSED_IN_TMS"]
    # nobody is messaged about them
    assert await world.value(
        "SELECT count(*) FROM conversation WHERE ndr_id = ANY($1)", ["NDR" + awb(n) for n in range(500, 590)]
    ) == 0  # fmt: skip
    closed_before = 130 if how == "the closed list is long" else 0
    assert await world.value("SELECT count(*) FROM ndr_event") == 260 - closed_before + 120
    await world.sweeps(worker.poller, 2)
    assert await world.statuses(250) == ["closed"]
    assert await world.alerts() == set()


# ------------------------------------------------------------------------ records and their storage


async def test_an_id_of_any_form_is_stored(world):
    world.seed(10)
    world.tenant.add("ODD-1", world.fake._now())
    poller = world.worker().poller
    await world.load(poller)
    world.tenant.add("0", world.fake._now())
    await world.run(poller, 1.1)
    assert await world.value("SELECT count(*) FROM ndr_event WHERE awb IN ('ODD-1', '0')") == 2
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
    await world.load(worker.poller)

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


async def test_the_same_bad_records_again_are_no_new_event(world):
    world.seed(5)
    spoil(world, 102, phone="12345")
    spoil(world, 104, ndr_id=None)  # the last one: also the anchor of the tail poll
    first = world.worker().poller
    await world.load(first)
    await first.close()
    since = await world.value("SELECT raised_at FROM alert")

    poller = world.worker().poller  # a restart remembers nothing in memory
    await world.sweeps(poller)
    assert await world.value("SELECT count(*) FROM feed_item_parked") == 2
    assert await world.value("SELECT raised_at FROM alert") == since
    assert await world.alerts() == {AlertKind.FEED_ITEMS_PARKED}
    assert not (await world.state())["sweep_doubt"]


async def test_a_parked_record_is_stored_once_it_is_repaired(world):
    world.seed(3)
    spoil(world, 101, phone="12345")
    worker = world.worker()
    await world.load(worker.poller)
    assert await world.stored(101) is None

    spoil(world, 101, phone="9000000001")
    await world.sweeps(worker.poller)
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
    await world.load(poller)
    assert await world.alerts() == {AlertKind.FEED_ITEMS_PARKED}
    world.close_in_tms(101)
    await world.sweeps(poller)
    assert await world.alerts() == set()


async def test_a_stored_ndr_that_turns_bad_stays_open(world):
    poller = (await world.loaded(3)).poller
    spoil(world, 101, phone="12345")
    spoil(world, 102, attempt_no="two")
    world.close_in_tms(100)
    await world.sweeps(poller)
    assert await world.statuses(100, 101, 102) == ["closed", "open", "open"]
    assert await world.value("SELECT count(*) FROM feed_item_parked") == 0


# ------------------------------------------------------------------------- the worker around it


async def test_one_of_two_workers_polls_and_the_other_takes_over(world):
    world.seed(10)
    first, second = world.worker().poller, world.worker().poller
    await world.load(first)
    reads = world.reads()
    assert await second.step() == 15.0
    assert world.reads() == reads and first.holding and not second.holding

    pid = first._connection.get_server_pid()
    await world.rows("SELECT pg_terminate_backend($1)", pid)
    for _ in range(50):
        await second.step()
        if second.holding and world.reads() > reads:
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
    poller.hint()  # a webhook does not shorten the wait
    assert await poller.step() == pytest.approx(300.0)
    await world.clock.sleep(300)
    await poller.step()
    assert AlertKind.TMS_AUTH_FAILED not in await world.alerts()


async def test_webhook_hints_lead_to_one_early_poll(world):
    poller = (await world.loaded(10)).poller
    await world.run(poller, 1.5)
    app = FastAPI()
    app.include_router(tms_webhook_router(world.db, world.recorder))
    poller._wake.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        for _ in range(10):
            assert (await http.post("/api/tms/webhook", json={"type": "ndr.created"})).status_code == 202
    await asyncio.wait_for(poller._wake.wait(), 5)
    await asyncio.sleep(0.2)  # the rest of the notifications
    reads = world.reads()
    if (await poller.step()) > 0:  # the last poll was less than 20 s ago
        await world.clock.sleep(20)
        await poller.step()
    assert world.reads() == reads + 1
    poller.hint()
    waits = await poller.step()
    assert 0 < waits <= 20 and world.reads() == reads + 1


async def test_the_worker_opens_the_conversations_it_ingests(world):
    world.seed(3)
    worker = world.worker()
    await world.load(worker.poller)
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
    await world.load(worker.poller)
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
