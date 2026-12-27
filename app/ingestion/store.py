"""Every state change of the poller (LLD 03 §2, §3.7, §3.8). The poller itself only reads the TMS.

Each method is one transaction that locks the ``poll_state`` row first. Those that move a sweep
compare the sweep and its page with what the caller read. If another poller got there first they
change nothing and return False or None.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.core.crypto import Crypto
from app.core.enums import AlertKind
from app.core.records import PollStateRow
from app.db.pool import Database
from app.db.repos.ingestion import ParkedItemRepo, PollStateRepo
from app.db.repos.shipments import NdrRepo, UnseenNdr
from app.db.tx import Tx
from app.domain.brands import BrandConfig
from app.ingestion.upsert import NdrUpserter, UnusableRecord, payload_of
from app.recorder.recorder import Recorder
from app.tms.models import BadItem, NdrItem

log = logging.getLogger(__name__)

STORE_BATCH = 50
CATCHUP_GAP = timedelta(minutes=5)
_IDS_IN_ALERT = 20
# Cleared by a sweep that ran without a doubt and saw none of them.
_FEED_ALERTS = (
    AlertKind.FEED_ORDER_VIOLATION,
    AlertKind.FEED_CLOSURES_HELD,
    AlertKind.FEED_READ_FAILING,
    AlertKind.NDR_REOPENED,
)

Item = NdrItem | BadItem


@dataclass
class StoreResult:
    inserted: list[str] = field(default_factory=list)
    parked: int = 0
    reopened: list[str] = field(default_factory=list)
    order_broken: bool = False  # an unknown record stood before a known one in the same answer


def order_broken(known: Sequence[bool]) -> bool:
    return False in known and True in known[known.index(False) :]


class FeedStore:
    def __init__(
        self,
        db: Database,
        upsert: NdrUpserter,
        crypto: Crypto,
        recorder: Recorder,
        tenant_ref: str,
        sweep_cycle: timedelta,
    ) -> None:
        self._db = db
        self._upsert = upsert
        self._recorder = recorder
        self.tenant_ref = tenant_ref
        self._sweep_cycle = sweep_cycle
        self._states = PollStateRepo()
        self._ndrs = NdrRepo()
        self._parked = ParkedItemRepo(crypto)
        self._raised: set[AlertKind] = set()  # since the running sweep began

    async def state(self) -> PollStateRow:
        async with self._db.tx() as tx:
            return await self._states.get(tx, self.tenant_ref)

    async def known(self, items: Sequence[Item]) -> list[bool]:
        """Which of these the poller has seen before: stored by it, or parked."""
        async with self._db.tx() as tx:
            return await self._known(tx, items)

    # ---------------------------------------------------------------------------------- tail poll

    async def save_tail(self, items: Sequence[Item], *, total: int, at: datetime, first: bool) -> StoreResult:
        """New NDRs from the end of the open list, oldest first and in batches, so that a crash
        leaves an anchor for the next poll. ``first``: the first good poll of this process."""
        known = await self.known(items)
        brands = await self._upsert.brands_for(items)
        whole = StoreResult(order_broken=order_broken(known))
        batches = [items[i : i + STORE_BATCH] for i in range(0, len(items), STORE_BATCH)] or [[]]
        for number, batch in enumerate(batches, 1):
            async with self._db.tx() as tx:
                state = await self._states.lock(tx, self.tenant_ref)
                await self._store(tx, state, batch, whole, brands, at=at, is_new=True, sweep=False)
                if number < len(batches):
                    continue
                last = state.last_tail_at
                since = state.catchup_since
                if since is None and last is not None and (first or at - last > CATCHUP_GAP):
                    since = last
                await self._states.update(
                    tx,
                    self.tenant_ref,
                    open_total=total,
                    last_tail_at=at if last is None else max(at, last),
                    catchup_since=since,
                )
                if whole.order_broken:
                    await self._alert(tx, AlertKind.FEED_ORDER_VIOLATION, {"seen_by": "tail_poll"})
        return whole

    # -------------------------------------------------------------------------------------- sweep

    async def start_sweep(
        self,
        *,
        after: int,
        open_total: int,
        first_page: int,
        closed_total: int,
        at: datetime,
        marker: Sequence[str] | None = None,
    ) -> bool:
        """``marker``: the ids on the last page of the closed list, for the first load only."""
        async with self._db.tx() as tx:
            state = await self._states.lock(tx, self.tenant_ref)
            if state.sweep_id != after or state.next_page is not None:
                return False
            await self._states.update(
                tx,
                self.tenant_ref,
                sweep_id=after + 1,
                open_total=open_total,
                first_page=first_page,
                next_page=first_page,
                sweep_started_at=at,
                sweep_closed_total=closed_total,
                sweep_doubt=False,
                sweep_lookups=0,
                closed_marker=state.closed_marker if marker is None else list(marker),
            )
        self._raised.clear()
        return True

    async def save_sweep_page(
        self, sweep_id: int, page: int, items: Sequence[Item], at: datetime
    ) -> StoreResult | None:
        brands = await self._upsert.brands_for(items)
        async with self._db.tx() as tx:
            state = await self._states.lock(tx, self.tenant_ref)
            if (state.sweep_id, state.next_page) != (sweep_id, page):
                return None
            loading = state.load_completed_at is None
            known = await self._known(tx, items)
            result = StoreResult(order_broken=not loading and order_broken(known))
            await self._store(tx, state, items, result, brands, at=at, is_new=not loading, sweep=True)
            # New NDRs stand at the end of the list. One further up was pushed in, or was missed.
            surprise = not loading and False in known and page != state.first_page
            await self._states.update(
                tx,
                self.tenant_ref,
                next_page=page - 1,
                sweep_doubt=state.sweep_doubt or surprise or result.order_broken,
            )
            if result.order_broken:
                await self._alert(tx, AlertKind.FEED_ORDER_VIOLATION, {"seen_by": "sweep", "page": page})
        return result

    async def unseen(self, sweep_id: int) -> list[UnseenNdr]:
        async with self._db.tx() as tx:
            return await self._ndrs.unseen(tx, self.tenant_ref, sweep_id)

    async def doubt(self, sweep_id: int, *, unseen: int, closed_since: int) -> bool:
        """The TMS says that fewer NDRs have closed than this sweep would close."""
        async with self._db.tx() as tx:
            if not await self._at_end(tx, sweep_id):
                return False
            await self._states.update(tx, self.tenant_ref, sweep_doubt=True)
            detail = {"unseen": unseen, "closed_since": closed_since}
            await self._alert(tx, AlertKind.FEED_CLOSURES_HELD, detail)
        return True

    async def save_lookup(self, sweep_id: int, ndr_id: str, *, closed: bool, at: datetime) -> bool:
        async with self._db.tx() as tx:
            state = await self._at_end(tx, sweep_id)
            if state is None:
                return False
            if closed:
                await self._upsert.mark_closed(tx, self.tenant_ref, ndr_id, at)
            else:
                await self._ndrs.seen_open(tx, self.tenant_ref, [ndr_id], sweep_id, at)
            await self._states.update(tx, self.tenant_ref, sweep_lookups=state.sweep_lookups + 1)
        return True

    async def finish_sweep(
        self, sweep_id: int, *, close: Sequence[str], believed: bool, at: datetime
    ) -> bool:
        """``believed``: every unseen NDR is settled, so the next sweep starts from this closed total."""
        async with self._db.tx() as tx:
            state = await self._at_end(tx, sweep_id)
            if state is None:
                return False
            for ndr_id in close:
                await self._upsert.mark_closed(tx, self.tenant_ref, ndr_id, at)
            await self._end(
                tx,
                state,
                at,
                load_completed_at=state.load_completed_at or at,
                closed_total_base=state.sweep_closed_total if believed else state.closed_total_base,
            )
            await self._settle_alerts(tx, state, at)
        return True

    async def abort_sweep(self, sweep_id: int, page: int, at: datetime) -> bool:
        async with self._db.tx() as tx:
            state = await self._states.lock(tx, self.tenant_ref)
            if (state.sweep_id, state.next_page) != (sweep_id, page):
                return False
            await self._end(tx, state, at)
        return True

    async def read_failing(self, detail: dict[str, Any]) -> None:
        async with self._db.tx() as tx:
            await self._alert(tx, AlertKind.FEED_READ_FAILING, detail)

    # ----------------------------------------------------------------------------------- catch-up

    async def anchored(self, items: Sequence[Item], state: PollStateRow) -> bool:
        """This page of the closed list holds a record that was known before the gap."""
        ids = [item.ndr_id for item in items if item.ndr_id is not None]
        if not set(ids).isdisjoint(state.closed_marker):
            return True
        async with self._db.tx() as tx:
            return await self._ndrs.any_seen_by(tx, self.tenant_ref, ids, state.catchup_since)

    async def save_closed_page(self, items: Sequence[Item], at: datetime) -> StoreResult:
        """Stores the unknown ones as closed. One that cannot be used needs nobody any more."""
        result = StoreResult()
        brands = await self._upsert.brands_for(items)
        async with self._db.tx() as tx:
            state = await self._states.lock(tx, self.tenant_ref)
            ids = [item.ndr_id for item in items if item.ndr_id is not None]
            stored = {row.ndr_id for row in await self._ndrs.seen(tx, self.tenant_ref, ids)}
            stored |= set(state.closed_marker)  # they had closed before our first load
            for item in items:
                if isinstance(item, BadItem) or item.ndr_id in stored:
                    continue
                try:
                    inserted = await self._upsert.insert(
                        tx, self.tenant_ref, item, mark=state.sweep_id, is_new=True, status="closed",
                        brand=brands[item.brand], at=at,
                    )  # fmt: skip
                except UnusableRecord as error:
                    log.info("ingestion.closed_item_unusable", extra={"code": error.args[0]})
                    continue
                stored.add(item.ndr_id)
                if inserted:
                    result.inserted.append(item.ndr_id)
        return result

    async def end_catchup(self, since: datetime) -> None:
        async with self._db.tx() as tx:
            state = await self._states.lock(tx, self.tenant_ref)
            if state.catchup_since == since:
                await self._states.update(tx, self.tenant_ref, catchup_since=None)

    # --------------------------------------------------------------------------- inside a transaction

    async def _at_end(self, tx: Tx, sweep_id: int) -> PollStateRow | None:
        """The locked state when this sweep has read all its pages and is not finished."""
        state = await self._states.lock(tx, self.tenant_ref)
        return state if (state.sweep_id, state.next_page) == (sweep_id, 0) else None

    async def _end(self, tx: Tx, state: PollStateRow, at: datetime, **values: Any) -> None:
        await self._states.update(
            tx,
            self.tenant_ref,
            next_page=None,
            last_sweep_started_at=state.sweep_started_at,
            last_sweep_ended_at=at,
            **values,
        )

    async def _known(self, tx: Tx, items: Sequence[Item]) -> list[bool]:
        ids = [item.ndr_id for item in items if item.ndr_id is not None]
        stored = {row.ndr_id for row in await self._ndrs.seen(tx, self.tenant_ref, ids) if row.marked}
        keys = [self._parked.key(item.ndr_id, payload_of(item)) for item in items]
        parked = await self._parked.known(tx, self.tenant_ref, keys)
        return [item.ndr_id in stored or key in parked for item, key in zip(items, keys, strict=True)]

    async def _store(
        self,
        tx: Tx,
        state: PollStateRow,
        items: Sequence[Item],
        result: StoreResult,
        brands: dict[str, BrandConfig],
        *,
        at: datetime,
        is_new: bool,
        sweep: bool,
    ) -> None:
        """Records of the open list. A sweep marks every one; the tail poll only what is new to it."""
        mark = state.sweep_id
        ids = [item.ndr_id for item in items if item.ndr_id is not None]
        rows = await self._ndrs.seen(tx, self.tenant_ref, ids)
        reopened = [row.ndr_id for row in rows if not row.open]
        touched = [row.ndr_id for row in rows if sweep or not row.open or not row.marked]
        await self._ndrs.seen_open(tx, self.tenant_ref, touched, mark, at)
        stored = {row.ndr_id for row in rows}
        parked = 0
        for item in items:
            if item.ndr_id in stored:
                continue
            try:
                if isinstance(item, BadItem):
                    raise UnusableRecord(item.field)
                inserted = await self._upsert.insert(
                    tx, self.tenant_ref, item, mark=mark, is_new=is_new, status="open",
                    brand=brands[item.brand], at=at,
                )  # fmt: skip
            except UnusableRecord as error:
                await self._upsert.park(tx, self.tenant_ref, item, reason=error.args[0], at=at)
                parked += 1
                continue
            stored.add(item.ndr_id)
            if inserted:
                result.inserted.append(item.ndr_id)
        removed = await self._parked.remove(tx, self.tenant_ref, sorted(stored))
        result.parked += parked
        result.reopened += reopened
        if parked or removed:
            await self._parked_alert(tx, state.last_sweep_started_at or state.sweep_started_at or at)
        if reopened:
            await self._alert(tx, AlertKind.NDR_REOPENED, {"ndr_ids": reopened[:_IDS_IN_ALERT]})

    async def _alert(self, tx: Tx, kind: AlertKind, detail: dict[str, Any]) -> None:
        self._raised.add(kind)
        await self._recorder.raise_alert(tx, kind, detail)

    async def _parked_alert(self, tx: Tx, since: datetime) -> None:
        """Each sweep sees every record, so one not seen since a sweep began has left the feed."""
        count, ids = await self._parked.seen_since(tx, self.tenant_ref, since, _IDS_IN_ALERT)
        if count:
            await self._recorder.raise_alert(
                tx, AlertKind.FEED_ITEMS_PARKED, {"count": count, "ndr_ids": ids}
            )
        else:
            await self._recorder.clear_alert(tx, AlertKind.FEED_ITEMS_PARKED)

    async def _settle_alerts(self, tx: Tx, state: PollStateRow, at: datetime) -> None:
        await self._parked_alert(tx, state.sweep_started_at)
        took = at - state.sweep_started_at
        if state.load_completed_at is not None and took > 2 * self._sweep_cycle:
            detail = {"minutes": int(took.total_seconds() // 60), "pages": state.first_page}
            await self._recorder.raise_alert(tx, AlertKind.SWEEP_CYCLE_OVERRUN, detail)
        else:
            await self._recorder.clear_alert(tx, AlertKind.SWEEP_CYCLE_OVERRUN)
        if not state.sweep_doubt:
            for kind in _FEED_ALERTS:
                if kind not in self._raised:
                    await self._recorder.clear_alert(tx, kind)
