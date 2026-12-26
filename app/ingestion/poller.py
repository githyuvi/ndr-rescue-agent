"""The poller: baseline, cursor tick, rolling sweep and closure detection (LLD 03 §3).

One worker at a time is the poller: it holds an advisory lock on a dedicated connection. Everything
a restart needs is in ``poll_state``. ``step`` does at most one piece of work, so a test with its own
clock can drive the loop.
"""

import asyncio
import contextlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.config import Settings
from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import AlertKind, Priority
from app.core.records import PollStateRow
from app.db.pool import Database
from app.db.repos.ingestion import ParkedItemRepo, PollStateRepo
from app.db.repos.shipments import NdrRepo
from app.db.tx import Tx
from app.ingestion.checks import PER_PAGE, FeedChecks, IdPattern, sweep_interval
from app.ingestion.upsert import NdrUpserter, UpsertResult
from app.recorder.events import POLL_HINT
from app.recorder.recorder import Recorder
from app.tms.client import TmsClient
from app.tms.errors import TmsAuthError, TmsError, TmsProtocolError
from app.tms.models import FeedPage, NdrItem

log = logging.getLogger(__name__)

LOCK_NAME = "ndr-poller"
LOCK_RETRY_S = 15.0
HINT_GAP = timedelta(seconds=5)
AUTH_BACKOFF_S = 300.0
ERROR_BACKOFF_S = 15.0
MIN_SWEEP_RETRY = timedelta(seconds=5)
PAGE_DEADLINE_S = 20.0
BASELINE_DEADLINE_S = 90.0  # a page may wait for the next minute of the P2 ceiling
CLOSURE_LOOKUPS = 20
MISMATCH_TICKS_TO_ALERT = 3
CLEAN_CYCLES_TO_TRUST = 3


class SweepMode(StrEnum):
    ROLLING = "rolling"
    FULL = "full"


@dataclass
class TickReport:
    pages_read: int = 0
    new_ndrs: int = 0
    max_total: int | None = None
    order_violation: bool = False
    count_mismatch: bool = False


def mode_of(state: PollStateRow) -> SweepMode:
    full = state.force_full_sweep or not state.cursor_trusted
    return SweepMode.FULL if full else SweepMode.ROLLING


def _force_full(state: PollStateRow) -> None:
    """A full sweep starts again from page 1, so that it covers the whole feed."""
    if mode_of(state) is SweepMode.ROLLING:
        state.sweep_page = 1
    state.force_full_sweep = True


def _seqs(page: FeedPage, state: PollStateRow) -> list[int]:
    """The numbers of the ids that fit the learned pattern. An id that does not is stored like any
    other; it only says nothing about the cursor."""
    pattern = IdPattern(state.id_prefix or "")
    return [s for i in page.items if i.ndr_id and (s := pattern.seq(i.ndr_id)) is not None]


class Poller:
    def __init__(
        self,
        db: Database,
        tms: TmsClient,
        upsert: NdrUpserter,
        crypto: Crypto,
        recorder: Recorder,
        clock: Clock,
        settings: Settings,
    ) -> None:
        self._db = db
        self._tms = tms
        self._upsert = upsert
        self._recorder = recorder
        self._clock = clock
        self._settings = settings
        self._states = PollStateRepo()
        self._ndrs = NdrRepo()
        self._parked = ParkedItemRepo(crypto)
        self.tenant_ref = tms.key.tenant_ref
        self._connection = None
        self.holding = False
        self._wake = asyncio.Event()
        self._hinted = False
        self._last_tick: datetime | None = None
        self._next_tick: datetime | None = None
        self._next_sweep: datetime | None = None
        self._mismatches = 0
        self._auth_ok = False

    # ------------------------------------------------------------------------------------- the loop

    def hint(self) -> None:
        """A webhook or NOTIFY poll_hint: run a cursor tick soon (not more than every 5 s)."""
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
            state = await self._load()
            if state.baseline_completed_at is None:
                await self.baseline()
                self._succeeded_first()
                await self._clear_auth_alert()
                return 0.0
            return await self._due_work(state)
        except TmsAuthError:
            log.error("ingestion.auth_failed")
            await self._raise_auth_alert()
            self._back_off(AUTH_BACKOFF_S)
            return AUTH_BACKOFF_S
        except TmsError as error:
            log.warning("ingestion.tms_failed", extra={"code": error.code})
        except Exception as error:  # the database is away, or a bug: the next step reads saved state
            log.error("ingestion.failed", extra={"code": type(error).__name__})
        self._back_off(ERROR_BACKOFF_S)
        return ERROR_BACKOFF_S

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

    async def _due_work(self, state: PollStateRow) -> float:
        now = self._clock.now()
        interval = self._settings.poll_interval
        hint_due = self._hinted and (self._last_tick is None or now - self._last_tick >= HINT_GAP)
        if self._next_tick is None or hint_due or now >= self._next_tick:
            self._hinted = False
            self._last_tick, self._next_tick = now, now + interval
            await self.cursor_tick()
            await self._clear_auth_alert()
        elif self._next_sweep is None or now >= self._next_sweep:
            await self._due_sweep()
        now = self._clock.now()
        wake = [self._next_tick, self._next_sweep or now]
        if self._hinted:
            wake.append(self._last_tick + HINT_GAP)
        return max(0.0, (min(wake) - now).total_seconds())

    async def _due_sweep(self) -> None:
        """A failed sweep page waits alone: it must never push the cursor tick back."""
        try:
            await self.sweep_step()
            state = await self._load()
        except TmsAuthError:  # the key is bad for the tick too
            raise
        except TmsError as error:
            log.warning("ingestion.sweep_failed", extra={"code": error.code})
        except Exception as error:
            log.error("ingestion.sweep_failed", extra={"code": type(error).__name__})
        else:
            self._next_sweep = self._clock.now() + sweep_interval(
                state.last_total, mode_of(state) is SweepMode.FULL, self._settings.sweep_target_cycle
            )
            return
        self._next_sweep = self._clock.now() + timedelta(seconds=ERROR_BACKOFF_S)

    def _succeeded_first(self) -> None:
        now = self._clock.now()
        self._last_tick, self._next_tick = now, now + self._settings.poll_interval

    def _back_off(self, seconds: float) -> None:
        now = self._clock.now()
        self._last_tick = now
        self._next_tick = now + max(self._settings.poll_interval, timedelta(seconds=seconds))
        self._next_sweep = now + max(MIN_SWEEP_RETRY, timedelta(seconds=seconds))

    # ------------------------------------------------------------------------------------- baseline

    async def baseline(self) -> None:
        """First boot only: every page is read and stored as backlog (T15)."""
        state = await self._load()
        state.baseline_started_at = self._clock.now()
        state.sweep_page = 1
        number, last_data_page, highest, total = 1, 1, 0, None
        while number is not None:
            page = await self._fetch(number, Priority.P2, BASELINE_DEADLINE_S)
            if page is None:  # unreadable: skip it, the sweep will try again
                if total is None:
                    raise TmsProtocolError("the first baseline page cannot be read")
                number = number + 1 if number * PER_PAGE < total else None
                continue
            total = page.total
            state.last_total = page.total
            await self._store(state, page, baseline_done=False)
            if page.items:
                last_data_page = number
                highest = max([highest, *_seqs(page, state)])
            number = page.next_page
        now = self._clock.now()
        state.cursor_seq, state.cursor_page = highest, last_data_page
        state.baseline_completed_at = state.last_full_sweep_at = now
        async with self._db.tx() as tx:
            await self._states.save(tx, state)

    # ---------------------------------------------------------------------------------- cursor tick

    async def cursor_tick(self) -> TickReport:
        report = TickReport()
        state = await self._load()
        before = state.cursor_seq or 0
        start = max(1, (state.cursor_page or 1) - 1)  # plus one page back
        lowest_read, last_data_page, found_cursor = None, None, False

        async def read(number: int) -> FeedPage | None:
            nonlocal lowest_read, last_data_page, found_cursor
            page = await self._fetch(number, Priority.P1, PAGE_DEADLINE_S)
            if page is None:
                return None
            report.pages_read += 1
            report.max_total = state.last_total = page.total
            await self._store(state, page, before=before, report=report)
            if page.items:
                last_data_page = max(last_data_page or 0, number)
            seqs = _seqs(page, state)
            if seqs:
                lowest_read = min(seqs) if lowest_read is None else min(lowest_read, min(seqs))
                if max(seqs) >= (state.cursor_seq or 0):
                    state.cursor_seq, state.cursor_page = max(seqs), number
                    found_cursor = True
                elif before in seqs and state.cursor_seq == before:
                    state.cursor_page = number
                    found_cursor = True
            return page

        number: int | None = start
        while number is not None:
            page = await read(number)
            if page is None:
                total = state.last_total or 0
                number = number + 1 if number * PER_PAGE < total else None
            else:
                number = page.next_page

        # the cursor item moved further back than one page: many NDRs left the feed
        number = start - 1
        while before and number >= 1 and (lowest_read is None or lowest_read > before):
            await read(number)
            number -= 1
        if not found_cursor and last_data_page is not None:
            state.cursor_page = min(state.cursor_page or last_data_page, last_data_page)

        async with self._db.tx() as tx:
            if report.max_total is not None:
                await self._check_count(tx, state, report)
            await self._states.save(tx, state)
        return report

    async def _check_count(self, tx: Tx, state: PollStateRow, report: TickReport) -> None:
        parked, _ = await self._parked.seen_since(tx, self.tenant_ref, self._parked_since(state))
        known_open = await self._ndrs.count_open(tx, self.tenant_ref) + parked
        report.count_mismatch = FeedChecks.count_mismatch(report.max_total, known_open)
        if not report.count_mismatch:
            self._mismatches = 0
            await self._recorder.clear_alert(tx, AlertKind.FEED_COUNT_MISMATCH)
            return
        _force_full(state)
        self._mismatches += 1
        if self._mismatches >= MISMATCH_TICKS_TO_ALERT:
            await self._recorder.raise_alert(
                tx,
                AlertKind.FEED_COUNT_MISMATCH,
                {"total": report.max_total, "known_open": known_open},
            )

    # ---------------------------------------------------------------------------------------- sweep

    async def sweep_step(self) -> TickReport:
        """Reads one page of the current sweep cycle."""
        report = TickReport()
        state = await self._load()
        number = state.sweep_page
        page = await self._fetch(number, Priority.P2, PAGE_DEADLINE_S)
        if page is None:  # skip the unreadable page, or the cycle would stick on it
            total = state.last_total or 0
            state.sweep_page = number + 1 if number * PER_PAGE < total else 1
            async with self._db.tx() as tx:
                await self._states.save(tx, state)
            if state.sweep_page == 1:
                await self._end_of_cycle()
            return report
        report.pages_read, report.max_total = 1, page.total
        if number == 1:
            state.sweep_cycle_new_found = 0
            async with self._db.tx() as tx:
                state.sweep_cycle_started_at = await tx.fetchval("SELECT now()")
            if not state.cursor_trusted:
                self._relearn(state, page)
        state.last_total = page.total
        state.sweep_page = page.next_page or 1
        forced_before = mode_of(state)
        await self._store(state, page, before=state.cursor_seq or 0, report=report)
        restarted = forced_before is SweepMode.ROLLING and mode_of(state) is SweepMode.FULL
        if page.next_page is None and not restarted:
            await self._end_of_cycle()
        return report

    def _relearn(self, state: PollStateRow, page: FeedPage) -> None:
        ids = [item.ndr_id for item in page.items if isinstance(item, NdrItem)]
        if not ids:
            return
        pattern = IdPattern(FeedChecks.learn_prefix(ids))
        if pattern.prefix != state.id_prefix and all(pattern.seq(i) is not None for i in ids):
            state.id_prefix = pattern.prefix
            state.cursor_seq = 0  # numbers of the old pattern do not compare with the new ones

    async def _end_of_cycle(self) -> None:
        state = await self._load()
        if state.sweep_cycle_started_at is None:
            return
        await self._confirm_closures(state.sweep_cycle_started_at)
        async with self._db.tx() as tx:
            await self._parked_alert(tx, state)
            now = await tx.fetchval("SELECT now()")
            if mode_of(state) is SweepMode.FULL:
                state.last_full_sweep_at = now
                state.force_full_sweep = False
                clean = state.sweep_cycle_new_found == 0
                state.clean_full_cycles = state.clean_full_cycles + 1 if clean else 0
                if not state.cursor_trusted and state.clean_full_cycles >= CLEAN_CYCLES_TO_TRUST:
                    state.cursor_trusted = True
                    await self._recorder.clear_alert(tx, AlertKind.FEED_ORDER_VIOLATION)
            if now - state.sweep_cycle_started_at > 2 * self._settings.sweep_target_cycle:
                await self._recorder.raise_alert(tx, AlertKind.SWEEP_CYCLE_OVERRUN)
            else:
                await self._recorder.clear_alert(tx, AlertKind.SWEEP_CYCLE_OVERRUN)
            await self._states.save(tx, state)

    async def _confirm_closures(self, cycle_started_at: datetime) -> None:
        """An NDR that the cycle did not see may only have moved pages: look it up before closing."""
        async with self._db.tx() as tx:
            candidates = await self._ndrs.sweep_candidates(
                tx, self.tenant_ref, cycle_started_at, CLOSURE_LOOKUPS
            )
        for candidate in candidates:
            try:
                item = await self._tms.find_ndr(
                    candidate.awb,
                    ndr_id=candidate.ndr_id,
                    priority=Priority.P2,
                    deadline=self._deadline(PAGE_DEADLINE_S),
                )
            except TmsProtocolError:  # this record is unreadable: it says nothing about the next one
                continue
            except TmsError as error:  # the rest are candidates again next cycle
                log.warning("ingestion.lookup_failed", extra={"code": error.code})
                return
            async with self._db.tx() as tx:
                if item is None or item.status == "closed":
                    await self._upsert.mark_closed(tx, self.tenant_ref, candidate.ndr_id)
                else:
                    await self._ndrs.touch_open(tx, self.tenant_ref, [candidate.ndr_id])

    # ---------------------------------------------------------------------------------------- pages

    async def _fetch(self, number: int, priority: Priority, seconds: float) -> FeedPage | None:
        """None for an answer that is not a feed page (the client raises the alert)."""
        try:
            return await self._tms.list_ndr(
                "open", number, priority=priority, deadline=self._deadline(seconds)
            )
        except TmsProtocolError:
            return None

    async def _store(
        self,
        state: PollStateRow,
        page: FeedPage,
        *,
        baseline_done: bool = True,
        before: int = 0,
        report: TickReport | None = None,
    ) -> UpsertResult:
        """The page and the state it changes, in one transaction."""
        ids = [item.ndr_id for item in page.items if item.ndr_id is not None]
        if state.id_prefix is None and ids:
            state.id_prefix = FeedChecks.learn_prefix(ids)
        pattern = IdPattern(state.id_prefix or "")
        brands = await self._upsert.brands_for(page)
        async with self._db.tx() as tx:
            known = await self._ndrs.existing_ids(tx, self.tenant_ref, ids)
            known |= await self._parked.known(tx, self.tenant_ref, ids)
            violation = baseline_done and FeedChecks.order_violation(ids, before, known, pattern)
            result = await self._upsert.upsert_page(tx, self.tenant_ref, page, baseline_done, brands)
            if result.parked or result.unparked:
                await self._parked_alert(tx, state)
            state.sweep_cycle_new_found += len(result.inserted)
            if violation:
                _force_full(state)
                state.cursor_trusted, state.clean_full_cycles = False, 0
                await self._recorder.raise_alert(tx, AlertKind.FEED_ORDER_VIOLATION)
            await self._states.save(tx, state)
        if report is not None:
            report.new_ndrs += len(result.inserted)
            report.order_violation |= violation
        return result

    def _parked_since(self, state: PollStateRow) -> datetime:
        """A record not seen since then has left the feed: every sweep cycle reads every page."""
        return (state.sweep_cycle_started_at or self._clock.now()) - 2 * self._settings.sweep_target_cycle

    async def _parked_alert(self, tx: Tx, state: PollStateRow) -> None:
        count, ids = await self._parked.seen_since(tx, self.tenant_ref, self._parked_since(state))
        if count:
            detail = {"count": count, "ndr_ids": ids}
            await self._recorder.raise_alert(tx, AlertKind.FEED_ITEMS_PARKED, detail)
        else:
            await self._recorder.clear_alert(tx, AlertKind.FEED_ITEMS_PARKED)

    async def _load(self) -> PollStateRow:
        async with self._db.tx() as tx:
            row = await self._states.get(tx, self.tenant_ref)
        # a copy that can be changed: the stored rows are frozen
        values = {"tenant_ref": self.tenant_ref} if row is None else dict(row)
        return _State(**values)

    def _deadline(self, seconds: float) -> Deadline:
        return Deadline.after(self._clock, seconds)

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


class _State(PollStateRow):
    """The poller's working copy of its row."""

    model_config = {**PollStateRow.model_config, "frozen": False}
