"""The poller's decisions with a stub TMS and store, and the webhook body. Nothing is running."""

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from app.api.tms_webhook import MAX_BODY, tms_webhook_router
from app.config import Settings
from app.core.records import PollStateRow
from app.ingestion.poller import Poller, next_minute, pages_for
from app.ingestion.store import StoreResult, order_broken
from app.tms.errors import TmsNoSlot, TmsUnavailable
from app.tms.models import FeedPage


def test_pages_for():
    assert [pages_for(n) for n in (0, 1, 50, 51, 2000, 2001)] == [1, 1, 1, 2, 40, 41]


def test_next_minute():
    assert next_minute(datetime(2026, 12, 24, 23, 59, 59, 9, UTC)) == datetime(2026, 12, 25, tzinfo=UTC)


def test_the_order_is_broken_only_by_an_unknown_record_before_a_known_one():
    assert order_broken([True, False, True])
    for fine in ([], [False], [True, True, False, False], [False, False], [True]):
        assert not order_broken(fine)


class _Feed:
    """The open and closed lists as numbers. ``on_read`` lets a test change them between two reads."""

    def __init__(self, open_, closed=()) -> None:
        self.open, self.closed = list(open_), list(closed)
        self.reads, self.errors = [], []
        self.on_read = lambda: None
        self.key = SimpleNamespace(tenant_ref="t")

    async def list_ndr(self, status, page, *, priority, deadline):
        self.reads.append((status, page))
        if self.errors:
            raise self.errors.pop(0)
        rows = self.open if status == "open" else self.closed
        items = [SimpleNamespace(ndr_id=n) for n in rows[(page - 1) * 50 : page * 50]]
        total = len(rows)
        self.on_read()
        return FeedPage(items, page, total, page + 1 if page * 50 < total else None)


class _Store:
    def __init__(self, known, **state) -> None:
        self.ids, self.saved, self.calls = set(known), [], []
        self.row = PollStateRow(tenant_ref="t", **state)

    async def state(self):
        return self.row

    async def known(self, items):
        return [item.ndr_id in self.ids for item in items]

    async def save_tail(self, items, *, total, at, first):
        self.saved.append(([item.ndr_id for item in items], total, first))
        return StoreResult(order_broken=order_broken(await self.known(items)))

    async def read_failing(self, detail):
        self.calls.append(("read_failing", detail))

    async def abort_sweep(self, sweep_id, page, at):
        self.calls.append(("abort", sweep_id, page))
        return True


@pytest.fixture
def make(clock):
    def build(feed, store):
        poller = Poller(None, feed, store, None, clock, Settings(_env_file=None))
        poller._auth_ok = True

        async def held():
            return True

        poller._hold_lock = held
        return poller

    return build


def loaded(clock, **more):
    now = clock.now()
    return (
        dict(
            load_completed_at=now,
            last_sweep_started_at=now,
            last_sweep_ended_at=now,
            last_tail_at=now,
            sweep_id=1,
        )
        | more
    )


async def test_the_tail_is_one_page_when_little_is_new(make, clock):
    feed = _Feed(range(130))
    store = _Store(range(128), open_total=128, **loaded(clock))
    await make(feed, store).tail_poll(store.row)
    assert feed.reads == [("open", 3)]
    assert store.saved == [(list(range(100, 130)), 130, True)]


async def test_the_tail_finds_the_last_page_when_the_list_grew_or_shrank(make, clock):
    for length, known, reads in [
        (210, 200, [4, 5, 4]),  # onto a new page, which holds nothing we know
        (210, 205, [4, 5]),
        (100, 100, [4, 2]),  # two pages gone
        (320, 200, [4, 7, 6, 5, 4]),  # 120 new ones: back to the last known one
    ]:
        feed = _Feed(range(length))
        store = _Store(range(known), open_total=200, **loaded(clock))
        await make(feed, store).tail_poll(store.row)
        assert [page for _, page in feed.reads] == reads
        [(items, total, _)] = store.saved
        assert total == length and items == sorted(items)
        assert set(range(known, length)) <= set(items)


async def test_a_closure_between_two_reads_hides_nothing(make, clock):
    """The walk goes backward, and records only move that way."""
    feed = _Feed(range(320))
    feed.on_read = lambda: feed.open.pop(0)
    store = _Store(range(200), open_total=300, **loaded(clock))
    await make(feed, store).tail_poll(store.row)
    assert set(range(200, 320)) <= set(store.saved[0][0])


async def test_during_the_first_load_the_tail_stays_above_the_unread_pages(make, clock):
    feed = _Feed(range(500))
    store = _Store([], open_total=500, sweep_id=1, first_page=10, next_page=8)
    await make(feed, store).tail_poll(store.row)
    assert [page for _, page in feed.reads] == [10, 9]


async def test_what_is_due(make, clock):
    store = _Store([], open_total=0)
    poller = make(_Feed([]), store)

    def plan(**state):
        store.row = PollStateRow(tenant_ref="t", **state)
        now = clock.now()
        return [(work.__name__, due <= now) for due, work in poller._plan(store.row)]

    assert plan() == [("sweep_step", True)]
    assert plan(sweep_id=1, first_page=10, next_page=10) == [("sweep_step", True)]
    assert plan(sweep_id=1, first_page=10, next_page=9) == [("tail_poll", True), ("sweep_step", True)]
    done = loaded(clock)
    idle = [("tail_poll", True), ("closed_check", True), ("sweep_step", False)]
    assert plan(**done) == idle
    assert plan(**done, catchup_since=clock.now())[2] == ("catchup_step", True)
    assert plan(**done, first_page=10, next_page=4)[-1] == ("sweep_step", True)
    ago = clock.now() - timedelta(minutes=16)
    assert plan(**done | {"last_sweep_started_at": ago, "last_sweep_ended_at": ago}) == idle
    poller._sweep_wanted = True
    assert plan(**done | {"last_sweep_started_at": ago})[-1] == ("sweep_step", True)
    poller._sweep_wanted = False
    ago = clock.now() - timedelta(minutes=31)
    assert plan(**done | {"last_sweep_ended_at": ago})[-1] == ("sweep_step", True)


async def test_a_hint_brings_the_next_poll_forward_to_20_seconds(make, clock):
    feed = _Feed(range(10))
    store = _Store(range(10), open_total=10, **loaded(clock))
    poller = make(feed, store)
    await poller.tail_poll(store.row)
    due = poller._plan(store.row)[0][0]
    assert due == clock.now() + timedelta(seconds=60)
    poller.hint()
    assert poller._plan(store.row)[0][0] == clock.now() + timedelta(seconds=20)


async def test_no_slot_is_not_a_failure_but_five_failed_reads_end_a_sweep(make, clock):
    feed = _Feed(range(200))
    store = _Store(range(200), open_total=200, first_page=4, next_page=2, **loaded(clock, sweep_id=7))
    poller = make(feed, store)
    feed.errors = [TmsNoSlot("full") for _ in range(9)]
    for _ in range(9):
        await poller.sweep_step(store.row)
        assert poller._sweep_at == next_minute(clock.now())
    assert store.calls == []
    feed.errors = [TmsUnavailable("down") for _ in range(5)]
    for _ in range(4):
        await poller.sweep_step(store.row)
    assert store.calls == [] and poller._sweep_at == clock.now() + timedelta(seconds=15)
    await poller.sweep_step(store.row)
    assert store.calls == [("read_failing", {"read": "sweep", "page": 2}), ("abort", 7, 2)]


async def test_the_first_load_is_never_given_up(make, clock):
    feed = _Feed(range(200))
    store = _Store([], open_total=200, sweep_id=1, first_page=4, next_page=2)
    poller = make(feed, store)
    feed.errors = [TmsUnavailable("down") for _ in range(7)]
    for _ in range(7):
        await poller.sweep_step(store.row)
    assert {name for name, *_ in store.calls} == {"read_failing"}
    assert poller._sweep_at == clock.now() + timedelta(seconds=60)


class _Tx:
    pass


class _Db:
    @asynccontextmanager
    async def tx(self):
        yield _Tx()


class _Recorder:
    def __init__(self) -> None:
        self.events = []

    async def notify(self, tx, event) -> None:
        self.events.append(event)


@pytest.mark.parametrize(
    "body", [b'{"type": "ndr.created", "ndr_id": "NDR1"}', b"[1]", b"not json", b"", b"x" * (MAX_BODY + 1)]
)
async def test_the_webhook_accepts_anything_and_only_hints(body):
    recorder = _Recorder()
    app = FastAPI()
    app.include_router(tms_webhook_router(_Db(), recorder))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        response = await http.post("/api/tms/webhook", content=body)
    assert response.status_code == 202 and response.content == b""
    assert [e.channel for e in recorder.events] == ["poll_hint"]
