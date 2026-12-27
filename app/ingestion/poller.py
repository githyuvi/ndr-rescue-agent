"""The poller: first load, tail poll, sweep, closed check and catch-up (LLD 03 §3).

One worker at a time is the poller: it holds an advisory lock on a dedicated connection. Everything
a restart needs is in ``poll_state``. ``step`` does at most one piece of work, so a sweep of any length
never holds back the tail poll, and a test with its own clock can drive the loop.

The TMS is the source of truth: our own count of open NDRs is never compared with its total.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.config import Settings
from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import AlertKind, Priority
from app.core.records import PollStateRow
from app.db.pool import Database
from app.ingestion.store import FeedStore
from app.recorder.events import POLL_HINT
from app.recorder.recorder import Recorder
from app.tms.client import PER_PAGE, TmsClient
from app.tms.errors import TmsAuthError, TmsError, TmsNoSlot, TmsProtocolError
from app.tms.models import FeedPage

log = logging.getLogger(__name__)

LOCK_NAME = "ndr-poller"
LOCK_RETRY_S = 15.0
HINT_GAP = timedelta(seconds=20)  # anyone can call the webhook
AUTH_BACKOFF_S = 300.0
ERROR_BACKOFF_S = 15.0
RETRY = timedelta(seconds=15)
RETRY_SLOW = timedelta(seconds=60)
PAGE_FAILURES = 5
TAIL_DEADLINE_S = 90.0  # long enough for the next minute's slots, or a long walk would never end
PAGE_DEADLINE_S = 20.0
CLOSED_CHECK_EVERY = timedelta(minutes=5)
TAIL_SILENT_ALERT = timedelta(minutes=5)
LOOKUPS_PER_SWEEP = 20


def pages_for(total: int) -> int:
    return max(1, -(-total // PER_PAGE))


def next_minute(now: datetime) -> datetime:
    """When the TMS and the limiter count from zero again."""
    return now.replace(second=0, microsecond=0) + timedelta(minutes=1)


Work = Callable[[PollStateRow], Awaitable[None]]


@dataclass
class CatchUp:
    """In memory: a restart begins the catch-up again."""

    phase: Literal["back", "forward"] = "back"
    page: int | None = None  # None: the last page of the closed list


class Poller:
    def __init__(
        self,
        db: Database,
        tms: TmsClient,
        store: FeedStore,
        recorder: Recorder,
        clock: Clock,
        settings: Settings,
    ) -> None:
        self._db = db
        self._tms = tms
        self._store = store
        self._recorder = recorder
        self._clock = clock
        self._settings = settings
        self.tenant_ref = tms.key.tenant_ref
        self._connection = None
        self.holding = False
        self._wake = asyncio.Event()
        self._hinted = False
        now = clock.now()
        self._tail_at = self._check_at = self._catchup_at = self._sweep_at = now  # not before
        self._last_tail: datetime | None = None
        self._last_good_tail = now
        self._tail_fails = self._sweep_fails = 0
        self._first_tail = True
        self._sweep_wanted = False
        self._catchup = CatchUp()
        self._auth_ok = False
        self._paused_until = now

    # ------------------------------------------------------------------------------------- the loop

    def hint(self) -> None:
        """A webhook or NOTIFY poll_hint: poll the tail soon (not more than every 20 s)."""
        self._hinted = True
        self._wake.set()

    async def run(self, stop: asyncio.Event) -> None:
        loop = asyncio.create_task(self._loop())
        stopped = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait({loop, stopped}, return_when=asyncio.FIRST_COMPLETED)
            if loop.done():
                loop.result()
        finally:
            for task in (loop, stopped):
                task.cancel()
            await asyncio.gather(loop, stopped, return_exceptions=True)
            await self.close()

    async def _loop(self) -> None:
        while True:
            self._wake.clear()  # before the step, so a hint during it is not lost
            delay = await self.step()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), delay)

    async def step(self) -> float:
        """Do the one piece of work that is due. Returns the seconds until the next."""
        try:
            if not await self._hold_lock():
                return LOCK_RETRY_S
            state = await self._store.state()
            now = self._clock.now()
            if now < self._paused_until:
                return (self._paused_until - now).total_seconds()
            plan = self._plan(state)
            for due_at, work in plan:
                if now >= due_at:
                    await work(state)
                    return 0.0
            return (min(due_at for due_at, _ in plan) - now).total_seconds()
        except TmsAuthError:
            log.error("ingestion.auth_failed")
            await self._raise_auth_alert()
            return self._pause(AUTH_BACKOFF_S)
        except Exception as error:  # the database is away, or a bug: the next step reads saved state
            log.error("ingestion.failed", extra={"code": type(error).__name__})
            return self._pause(ERROR_BACKOFF_S)

    def _plan(self, state: PollStateRow) -> list[tuple[datetime, Work]]:
        """What there is to do, the most urgent first, and when each is due (LLD 03 §3.1)."""
        plan: list[tuple[datetime, Work]] = []
        loaded = state.load_completed_at is not None
        # during the first load: not before its first page is stored, or nothing would be known yet
        if loaded or (state.next_page is not None and state.next_page < state.first_page):
            due = self._tail_at
            if self._hinted and self._last_tail is not None:
                due = min(due, self._last_tail + HINT_GAP)
            plan.append((due, self.tail_poll))
        if loaded:
            plan.append((self._check_at, self.closed_check))
            if state.catchup_since is not None:
                plan.append((self._catchup_at, self.catchup_step))
        plan.append((self._sweep_due(state), self.sweep_step))
        return plan

    def _sweep_due(self, state: PollStateRow) -> datetime:
        if state.next_page is not None or state.load_completed_at is None:
            return self._sweep_at
        cycle = self._settings.sweep_target_cycle
        due = state.last_sweep_ended_at + 2 * cycle
        if self._sweep_wanted:
            due = min(due, state.last_sweep_started_at + cycle)
        return max(due, self._sweep_at)

    def _pause(self, seconds: float) -> float:
        self._paused_until = self._clock.now() + timedelta(seconds=seconds)
        return seconds

    def _retry_at(self, error: TmsError, failures: int) -> datetime:
        now = self._clock.now()
        if isinstance(error, TmsNoSlot):  # not a failure: the minute's slots are used up
            return next_minute(now)
        return now + (RETRY if failures < PAGE_FAILURES else RETRY_SLOW)

    async def close(self) -> None:
        """Releases the lock: PostgreSQL frees it with the connection."""
        connection, self._connection, self.holding = self._connection, None, False
        if connection is not None:
            with contextlib.suppress(Exception):
                await connection.close(timeout=5)

    async def _hold_lock(self) -> bool:
        if self._connection is not None:
            try:
                await self._connection.execute("SELECT 1", timeout=5)
            except Exception:  # the connection is gone, and the lock with it
                log.warning("ingestion.lock_connection_lost")
                await self.close()
        if self._connection is None:
            self._connection = await self._db.connect_dedicated()
            await self._connection.add_listener(POLL_HINT, lambda *_: self.hint())
        if not self.holding:
            self.holding = await self._connection.fetchval(
                "SELECT pg_try_advisory_lock(hashtext($1))", LOCK_NAME
            )
        return self.holding

    # ------------------------------------------------------------------------------------ tail poll

    async def tail_poll(self, state: PollStateRow) -> None:
        """New NDRs: the end of the open list, back to the last one we know."""
        started = self._clock.now()
        self._hinted, self._last_tail = False, started
        try:
            await self._read_tail(state)
        except TmsAuthError:
            raise
        except TmsError as error:
            log.warning("ingestion.tail_failed", extra={"code": error.code})
            self._tail_fails += not isinstance(error, TmsNoSlot)
            self._tail_at = self._retry_at(error, self._tail_fails)
            if self._clock.now() - self._last_good_tail > TAIL_SILENT_ALERT:
                await self._store.read_failing({"read": "tail_poll"})
            return
        self._first_tail, self._tail_fails = False, 0
        self._last_good_tail = self._clock.now()
        self._tail_at = started + self._settings.poll_interval

    async def _read_tail(self, state: PollStateRow) -> None:
        # during the first load, the pages above next_page are the ones already read
        lowest = 1 if state.load_completed_at is not None else state.next_page + 1
        number = pages_for(state.open_total or 0)
        page = await self._open(number, Priority.P1, TAIL_DEADLINE_S)
        for _ in range(3):  # the list grew or shrank: this was not the last page, drop it
            if number == pages_for(page.total):
                break
            number = pages_for(page.total)
            page = await self._open(number, Priority.P1, TAIL_DEADLINE_S)
        total, items = page.total, page.items
        while number > lowest and not any(await self._store.known(page.items)):
            number -= 1
            page = await self._open(number, Priority.P1, TAIL_DEADLINE_S)
            items = [*page.items, *items]
        result = await self._store.save_tail(items, total=total, at=self._clock.now(), first=self._first_tail)
        self._sweep_wanted |= result.order_broken

    # --------------------------------------------------------------------------------- closed check

    async def closed_check(self, state: PollStateRow) -> None:
        """Something has closed when the closed total of the TMS has moved since the last sweep."""
        try:
            closed = await self._closed_total()
        except TmsAuthError:
            raise
        except TmsError as error:
            log.warning("ingestion.check_failed", extra={"code": error.code})
            self._check_at = self._clock.now() + RETRY_SLOW
            return
        self._sweep_wanted |= closed != state.closed_total_base
        self._check_at = self._clock.now() + CLOSED_CHECK_EVERY

    # ------------------------------------------------------------------------------------- catch-up

    async def catchup_step(self, state: PollStateRow) -> None:
        """NDRs that opened and closed while we were not looking: one page of the closed list."""
        try:
            await self._catch_up(state)
        except TmsAuthError:
            raise
        except TmsNoSlot:
            self._catchup_at = next_minute(self._clock.now())
        except TmsError as error:
            log.warning("ingestion.catchup_failed", extra={"code": error.code})
            self._catchup = CatchUp()
            self._catchup_at = self._clock.now() + RETRY_SLOW

    async def _catch_up(self, state: PollStateRow) -> None:
        walk = self._catchup
        if walk.page is None:
            walk.page = pages_for(await self._closed_total())
            return
        page = await self._closed(walk.page)
        if walk.phase == "back":  # stores nothing: a backward read of this list can skip a record
            if walk.page == 1 or await self._store.anchored(page.items, state):
                walk.phase = "forward"
            else:
                walk.page -= 1
            return
        await self._store.save_closed_page(page.items, self._clock.now())
        if page.next_page is not None:
            walk.page = page.next_page
            return
        await self._store.end_catchup(state.catchup_since)
        self._catchup = CatchUp()

    # ---------------------------------------------------------------------------------------- sweep

    async def sweep_step(self, state: PollStateRow) -> None:
        """Starts a sweep, reads one page of it, or does one piece of its end."""
        try:
            if state.next_page is None:
                await self._start_sweep(state)
            elif state.next_page > 0:
                page = await self._open(state.next_page, Priority.P2, PAGE_DEADLINE_S)
                await self._store.save_sweep_page(
                    state.sweep_id, state.next_page, page.items, self._clock.now()
                )
            else:
                await self._end_sweep(state)
        except TmsAuthError:
            raise
        except TmsError as error:
            log.warning("ingestion.sweep_failed", extra={"code": error.code})
            self._sweep_fails += not isinstance(error, TmsNoSlot)
            self._sweep_at = self._retry_at(error, self._sweep_fails)
            if self._sweep_fails >= PAGE_FAILURES and not isinstance(error, TmsNoSlot):
                await self._sweep_failing(state)
            return
        self._sweep_fails = 0

    async def _sweep_failing(self, state: PollStateRow) -> None:
        """A page is never skipped: its NDRs would look closed. The first load is never given up."""
        await self._store.read_failing({"read": "sweep", "page": state.next_page or 0})
        if state.load_completed_at is not None and state.next_page is not None:
            await self._store.abort_sweep(state.sweep_id, state.next_page, self._clock.now())
            self._sweep_fails, self._sweep_wanted = 0, True

    async def _start_sweep(self, state: PollStateRow) -> None:
        marker = None
        if state.load_completed_at is None:
            open_total = (await self._open(1, Priority.P2, PAGE_DEADLINE_S)).total
            closed_total = await self._closed_total()
            last = await self._closed(pages_for(closed_total))
            marker = [item.ndr_id for item in last.items if item.ndr_id is not None]
        else:
            open_total, closed_total = state.open_total or 0, await self._closed_total()
        started = await self._store.start_sweep(
            after=state.sweep_id,
            open_total=open_total,
            first_page=pages_for(open_total),
            closed_total=closed_total,
            at=self._clock.now(),
            marker=marker,
        )
        if started:
            self._sweep_wanted = False

    async def _end_sweep(self, state: PollStateRow) -> None:
        """What the sweep did not see has closed, unless there is a reason to doubt it. In doubt the
        TMS is asked about each NDR instead."""
        unseen = await self._store.unseen(state.sweep_id)
        if unseen and not state.sweep_doubt:
            closed_since = await self._closed_total() - state.closed_total_base
            if len(unseen) > closed_since:
                await self._store.doubt(state.sweep_id, unseen=len(unseen), closed_since=closed_since)
                return
        if unseen and state.sweep_doubt and state.sweep_lookups < LOOKUPS_PER_SWEEP:
            ndr = unseen[0]
            closed = await self._is_closed(ndr.awb, ndr.ndr_id)
            await self._store.save_lookup(state.sweep_id, ndr.ndr_id, closed=closed, at=self._clock.now())
            return
        await self._store.finish_sweep(
            state.sweep_id,
            close=[] if state.sweep_doubt else [ndr.ndr_id for ndr in unseen],
            believed=not (unseen and state.sweep_doubt),
            at=self._clock.now(),
        )

    # ---------------------------------------------------------------------------------------- reads

    async def _open(self, number: int, priority: Priority, seconds: float) -> FeedPage:
        page = await self._tms.list_ndr(
            "open", number, priority=priority, deadline=Deadline.after(self._clock, seconds)
        )
        await self._clear_auth_alert()
        return page

    async def _closed(self, number: int) -> FeedPage:
        return await self._tms.list_ndr(
            "closed", number, priority=Priority.P2, deadline=Deadline.after(self._clock, PAGE_DEADLINE_S)
        )

    async def _closed_total(self) -> int:
        return (await self._closed(1)).total

    async def _is_closed(self, awb: str, ndr_id: str) -> bool:
        """Only what the TMS says: an NDR it does not know, or cannot be read, counts as open."""
        try:
            item = await self._tms.find_ndr(
                awb,
                ndr_id=ndr_id,
                priority=Priority.P2,
                deadline=Deadline.after(self._clock, PAGE_DEADLINE_S),
            )
        except TmsProtocolError:
            return False
        return item is not None and item.status == "closed"

    async def _raise_auth_alert(self) -> None:
        self._auth_ok = False
        with contextlib.suppress(Exception):
            async with self._db.tx() as tx:
                await self._recorder.raise_alert(
                    tx, AlertKind.TMS_AUTH_FAILED, {"tenant_ref": self.tenant_ref}
                )

    async def _clear_auth_alert(self) -> None:
        if not self._auth_ok:
            async with self._db.tx() as tx:
                await self._recorder.clear_alert(tx, AlertKind.TMS_AUTH_FAILED)
            self._auth_ok = True
