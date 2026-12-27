"""The real poller against a feed that lives: days in seconds, with faults (LLD 03 §3.12).

NDRs arrive and close at random, reads fail, records are odd, and other calls use the same key. The
truth is written down beside the feed, and compared with the database at the end. The short runs are
part of the suite; ``--full-simulation`` adds whole days at up to 20,000 open NDRs (some minutes).
"""
# ruff: noqa: F401, F811  (fixtures are imported by name)

import asyncio
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pytest

from app.core.enums import AlertKind

from .test_ingestion import TENANT, World, world
from .virtual_time import clock, db

NEVER = datetime.max
HOUR = timedelta(hours=1)
FAR = 50  # rows of the list that count as its middle


class Killed(BaseException):
    """The process dies here. Not an Exception, so the poller cannot catch it."""


@dataclass
class Report:
    lost: list[str]
    wrongly_closed: list[str]
    never_noticed: list[str]
    found_min: list[float]
    closed_min: list[float]
    requests_a_minute: float
    alerts: set[str] = field(default_factory=set)

    @staticmethod
    def middle_and_worst(values: list[float]) -> tuple[float, float]:
        ordered = sorted(values) or [0.0]
        return round(ordered[len(ordered) // 2], 1), round(ordered[-1], 1)


class Courier:
    """Moves the feed as time passes, and keeps the truth."""

    def __init__(self, world: World, open_now: int, new: float, closed: float, *, seed: int, other=5.0):
        self.world, self.rng = world, random.Random(seed)
        self.count = 0
        self.appeared: dict[str, datetime] = {}
        self.closed_at: dict[str, datetime] = {}
        self.reopened: set[str] = set()
        self.unusable: set[str] = set()
        self.events: list[tuple[datetime, int, object]] = []
        self.start = world.clock.now()
        for _ in range(open_now):
            self.arrive(odd=False)
        self.open = list(world.tenant.ndrs)
        self.rates = {"new": new / 1440, "close": closed / 1440, "other": other}  # a minute
        self.next = {kind: self._after(self.start, rate) for kind, rate in self.rates.items()}
        self.reads = 0
        self.raised: set[str] = set()
        self.kill: tuple[str, str | None, int] | None = None  # moment, method (None: any), calls until then
        self.killed = 0
        world.fake.error_rate = 0.08
        world.fake.before = self.before

    def _after(self, at: datetime, rate: float) -> datetime:
        return at + timedelta(minutes=self.rng.expovariate(rate)) if rate else NEVER.replace(tzinfo=at.tzinfo)

    async def before(self, path: str) -> None:
        """Before each request is answered: it took a moment, and the world has moved on."""
        await self.world.clock.sleep(self.rng.uniform(0.05, 0.3))
        self.reads += path == "/v1/ndr"
        self.move(self.world.clock.now())

    def at(self, moment: datetime, act) -> None:
        self.events.append((moment, len(self.events), act))
        self.events.sort(key=lambda e: e[:2])

    def move(self, until: datetime) -> None:
        while True:
            kind = min(self.next, key=self.next.get)
            if self.events and self.events[0][0] <= min(until, self.next[kind]):
                self.now = self.events[0][0]
                self.events.pop(0)[2]()
                continue
            if self.next[kind] > until:
                return
            self.now = self.next[kind]
            if kind == "new":
                self.arrive()
            elif kind == "close":
                self.close(self.rng.randrange(len(self.open)))
            else:  # a customer's call on the same key
                minute = self.now.replace(second=0, microsecond=0)
                self.world.fake.per_minute[next(iter(self.world.fake.tenants)), minute] += 1
            self.next[kind] = self._after(self.now, self.rates[kind])

    def arrive(self, *, odd: bool = True, position: int | None = None) -> str:
        self.count += 1
        awb = f"SIM{self.count:07d}"
        now = getattr(self, "now", self.start)
        record = self.world.tenant.add(awb, now.isoformat(), phone=f"9{self.count:09d}")
        stored = self.world.tenant.ndrs[awb]
        # ids without any order
        stored["ndr_id"] = record["ndr_id"] = ndr_id = f"NDR{self.rng.getrandbits(48):012X}"
        if odd and self.rng.random() < 0.02:
            stored["reason_code"] = self.rng.choice(["SOMETHING_NEW", "", "गलत पता", None])
        if odd and self.rng.random() < 0.01:
            stored["customer"]["phone"] = "none"
            self.unusable.add(ndr_id)
        if hasattr(self, "open"):
            if position is None:
                self.open.append(awb)
            else:
                before = self.open[position]
                self.open.insert(position, awb)
                self.world.tenant.move(awb, list(self.world.tenant.ndrs).index(before))
        self.appeared[ndr_id] = now
        return ndr_id

    def close(self, index: int) -> str:
        ndr = self.world.tenant.ndrs[self.open.pop(index)]
        ndr["status"] = "closed"
        self.closed_at[ndr["ndr_id"]] = self.now
        return ndr["ndr_id"]

    def close_many(self, count: int, *, tail: bool = False) -> None:
        for _ in range(count):
            self.close(len(self.open) - 1 if tail else self.rng.randrange(len(self.open)))

    def reopen(self) -> None:
        ndr_id = self.rng.choice(sorted(self.closed_at))
        [awb] = [a for a, n in self.world.tenant.ndrs.items() if n["ndr_id"] == ndr_id]
        self.world.tenant.ndrs[awb]["status"] = "open"
        del self.closed_at[ndr_id]
        self.reopened.add(ndr_id)
        order = {a: i for i, a in enumerate(self.world.tenant.ndrs)}
        self.open = sorted([*self.open, awb], key=order.get)

    # ------------------------------------------------------------------------------- the process

    async def idle(self, seconds: float) -> None:
        await self.world.clock.sleep(max(seconds, 0.01))
        self.move(self.world.clock.now())

    async def poll(self, hours: float, poller=None):
        """A worker that polls for so long, and is started again whenever it is killed."""
        end = self.world.clock.now() + hours * HOUR
        poller = poller or self.world.worker().poller
        while self.world.clock.now() < end:
            try:
                delay = await poller.step()
                self.raised |= await self.world.alerts()
            except Killed:
                await poller.close()
                await self.idle(self.rng.uniform(5, 60))
                poller = self.world.worker().poller
                self.arm(poller)
                continue
            await self.idle(min(delay, (end - self.world.clock.now()).total_seconds()))
        assert poller.holding  # or another one held the lock, and this one did nothing
        return poller

    def arm(self, poller) -> None:
        """Lets ``kill`` strike before a read, inside a transaction, or after its commit."""
        store, upsert = poller._store, poller._store._upsert

        def deadly(holder, name, moment):
            call = getattr(holder, name)

            async def wrapped(*args, **kwargs):
                if moment == "before":
                    self._strike(moment, name)
                result = await call(*args, **kwargs)
                if moment != "before":
                    self._strike(moment, name)
                return result

            setattr(holder, name, wrapped)

        deadly(poller._tms, "list_ndr", "before")
        deadly(upsert, "insert", "inside")
        for name in ("save_tail", "start_sweep", "save_sweep_page", "finish_sweep", "save_lookup",
                     "save_closed_page", "end_catchup"):  # fmt: skip
            deadly(store, name, "after")

    def _strike(self, moment: str, name: str) -> None:
        if self.kill is None or self.kill[0] != moment or self.kill[1] not in (None, name):
            return
        if self.kill[2] > 1:
            self.kill = (*self.kill[:2], self.kill[2] - 1)
            return
        self.kill = None
        self.killed += 1
        raise Killed

    # -------------------------------------------------------------------------------- the verdict

    async def report(self, noticed_within: timedelta = HOUR) -> Report:
        now = self.world.clock.now()
        self.move(now)
        rows = {r["ndr_id"]: r for r in await self.world.rows("SELECT * FROM ndr_event")}
        parked = {r["ndr_id"] for r in await self.world.rows("SELECT ndr_id FROM feed_item_parked")}
        loaded = (await self.world.state())["load_completed_at"]
        lost, found, late, wrong, never = [], [], [], [], []
        for ndr_id, born in self.appeared.items():
            gone = self.closed_at.get(ndr_id)
            row = rows.get(ndr_id)
            if row is None:
                # closed before the first load came to its page, or unusable and closed meanwhile
                missed_by_load = born <= self.start and gone and gone <= loaded
                excused = missed_by_load or (gone and ndr_id in self.unusable)
                if ndr_id not in parked and not excused and (gone or now) - born >= timedelta(minutes=30):
                    lost.append(ndr_id)
                continue
            if born > self.start:
                found.append((row["first_seen_at"] - born).total_seconds() / 60)
            if row["tms_status"] == "closed":
                if gone is None or row["closed_seen_at"] < gone:
                    wrong.append(ndr_id)
                elif row["closed_seen_at"] != row["first_seen_at"]:
                    late.append((row["closed_seen_at"] - gone).total_seconds() / 60)
            elif gone and now - gone > noticed_within:
                never.append(ndr_id)
        minutes = (now - self.start).total_seconds() / 60
        return Report(lost, wrong, never, found, late, self.reads / minutes, self.raised)


@pytest.fixture
def courier(world):
    def start(open_now=600, new=1200, closed=600, *, seed=1, **more) -> Courier:
        return Courier(world, open_now, new, closed, seed=seed, **more)

    return start


def assert_nothing_wrong(report: Report) -> None:
    assert (report.lost, report.wrongly_closed, report.never_noticed) == ([], [], [])


# ----------------------------------------------------------------------------------- a healthy feed


async def test_a_healthy_feed(courier):
    c = courier(new=2000, closed=1500)
    await c.poll(6)
    report = await c.report()
    assert_nothing_wrong(report)
    assert max(report.found_min) <= 2.5 and max(report.closed_min) <= 30
    assert report.requests_a_minute < 6
    assert report.alerts <= {AlertKind.FEED_ITEMS_PARKED}
    assert c.world.fake.statuses[429] <= 3  # the minute's edge


@pytest.mark.full
@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize(
    ("open_now", "new", "closed", "found", "noticed", "budget"),
    [(2000, 400, 100, 2, 30, 6), (4000, 2000, 400, 2.5, 30, 12), (20000, 4000, 1000, 3, 180, 16)],
)
async def test_a_whole_day(courier, open_now, new, closed, found, noticed, budget, seed):
    c = courier(open_now, new, closed, seed=seed)
    await c.poll(24)
    report = await c.report(noticed_within=timedelta(minutes=noticed))
    print(
        f"\n{open_now} open, seed {seed}: found {report.middle_and_worst(report.found_min)} min, closure "
        f"{report.middle_and_worst(report.closed_min)} min, {report.requests_a_minute:.1f} a minute, "
        f"alerts {sorted(report.alerts)}, 429 {c.world.fake.statuses[429]}"
    )
    assert_nothing_wrong(report)
    assert max(report.found_min) <= found and report.requests_a_minute <= budget
    assert max(report.closed_min) <= noticed
    if open_now <= 4000:
        assert report.alerts <= {AlertKind.FEED_ITEMS_PARKED}


# ------------------------------------------------------------------------------------------ faults


def scale(request) -> dict:
    """Small and busy in the suite; the size of the design with ``--full-simulation``."""
    full = request.config.getoption("--full-simulation")
    return {"open_now": 4000, "new": 2000, "closed": 400} if full else {}


@pytest.mark.parametrize("seed", [1, 2])
async def test_eight_hours_down(courier, request, seed):
    c = courier(**scale(request), seed=seed)
    poller = await c.poll(2)
    await poller.close()
    await c.idle(8 * 3600)
    await c.poll(3)
    assert_nothing_wrong(await c.report())


@pytest.mark.parametrize("hours", [0.2, 2, 8])
async def test_the_tms_is_down_while_the_worker_runs(courier, request, hours):
    c = courier(**scale(request))
    poller = await c.poll(2)
    c.world.fake.error_rate = 1.0
    await c.poll(hours, poller)
    c.world.fake.error_rate = 0.08
    await c.poll(3, poller)
    assert_nothing_wrong(await c.report())


@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_a_process_that_dies_all_the_time(courier, request, seed):
    c = courier(**scale(request), seed=seed)
    poller = c.world.worker().poller
    c.arm(poller)

    def strike(moment):
        c.kill = (moment, None, 1)

    for _ in range(60):
        moment = c.rng.choice(["before", "inside", "after"])
        c.at(c.start + c.rng.uniform(0, 5) * HOUR, lambda m=moment: strike(m))
    poller = await c.poll(5, poller)
    c.kill = None
    await c.poll(2, poller)
    assert c.killed > 20
    assert_nothing_wrong(await c.report())


@pytest.mark.parametrize(
    ("during", "kill"),
    [
        ("the first load", ("after", "save_sweep_page", 5)),
        ("the first load", ("inside", "insert", 130)),
        ("a long tail walk", ("inside", "insert", 120)),  # in the third batch of new NDRs
        ("a sweep", ("after", "save_sweep_page", 4)),
        ("a catch-up", ("after", "save_closed_page", 1)),
        ("a catch-up", ("after", "save_closed_page", 2)),
    ],
)
async def test_a_process_that_dies_in_the_middle_of(courier, during, kill):
    c = courier()
    poller = c.world.worker().poller
    c.arm(poller)
    if during == "the first load":
        c.kill = kill
    poller = await c.poll(2, poller)
    if during != "the first load":
        if during != "a sweep":
            await poller.close()
            await c.idle(8 * 3600)
            c.close_many(150, tail=True)  # so that the catch-up has several pages
            poller = c.world.worker().poller
            c.arm(poller)
        c.kill = kill
    await c.poll(3, poller)
    assert c.killed == 1
    assert_nothing_wrong(await c.report())


@pytest.mark.parametrize("tail", [False, True])
async def test_many_close_at_once(courier, request, tail):
    c = courier(**scale(request))
    c.at(c.start + 2 * HOUR, lambda: c.close_many(300, tail=tail))
    await c.poll(5)
    assert_nothing_wrong(await c.report())


@pytest.mark.parametrize("which", ["a middle page", "the last page"])
async def test_one_page_fails_for_half_an_hour(courier, request, which):
    c = courier(**scale(request))
    begin, end = c.start + 2 * HOUR, c.start + 2.5 * HOUR

    def fails(path, query):
        page = len(c.open) // 100 if which == "a middle page" else -(-len(c.open) // 50)
        now = c.world.clock.now()
        return begin < now < end and query.get("status") == "open" and query.get("page") == str(page)

    c.world.fake.fail = fails
    await c.poll(5)
    report = await c.report()
    assert_nothing_wrong(report)
    assert AlertKind.FEED_READ_FAILING in report.alerts


async def test_records_inserted_in_the_middle(courier, request):
    c = courier(**scale(request))
    for _ in range(30):
        when = c.start + c.rng.uniform(1, 5) * HOUR
        c.at(when, lambda: c.arrive(position=c.rng.randrange(1, len(c.open) - FAR)))
    await c.poll(8)
    report = await c.report()
    assert_nothing_wrong(report)
    assert AlertKind.FEED_ORDER_VIOLATION in report.alerts


async def test_empty_answers_for_twenty_minutes(courier, request):
    c = courier(**scale(request))
    c.at(c.start + 2 * HOUR, lambda: setattr(c.world.fake, "empty", True))
    c.at(c.start + 2 * HOUR + timedelta(minutes=20), lambda: setattr(c.world.fake, "empty", False))
    await c.poll(6)
    assert_nothing_wrong(await c.report())


async def test_closed_ndrs_that_come_back(courier, request):
    c = courier(**scale(request))
    for _ in range(5):
        c.at(c.start + 3 * HOUR, c.reopen)
    await c.poll(6)
    report = await c.report()
    assert_nothing_wrong(report)
    assert AlertKind.NDR_REOPENED in report.alerts


async def test_two_pollers_without_the_lock(courier, request):
    """A stalled process that outlived its lock, for an hour."""
    c = courier(**scale(request))
    first = await c.poll(2)
    second = c.world.worker().poller

    async def held():
        return True

    second._hold_lock, second.holding = held, True
    await asyncio.gather(c.poll(1, first), c.poll(1, second))
    await c.poll(3, first)
    assert_nothing_wrong(await c.report())
