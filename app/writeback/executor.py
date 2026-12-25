"""WriteBack: the only maker of outbox rows and the only caller of the TMS write methods (I5, LLD 08).

``request`` adds a row inside the caller's transaction. ``execute`` sends it, always with the same
idempotency key. ``resume`` (the write_retry job) and ``recover`` make sure that a write on our own
key ends final, or stays pending with a job.
"""

import logging
import random
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, Literal

from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Action, AlertKind, JobKind, Priority, Source, TimelineType, WriteStatus
from app.core.ids import new_ulid
from app.core.records import ConversationRow, NewJob, NewWrite, Sealed, WriteRow
from app.core.writes import (
    Confirmed,
    Failed,
    Pending,
    Reconciled,
    Refused,
    Rejected,
    WriteHandle,
    WriteResult,
)
from app.db.pool import Database
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.db.repos.write import WriteRepo
from app.db.tx import Tx
from app.jobs.queue import JobQueue
from app.recorder.events import WriteUpdated
from app.recorder.recorder import Recorder
from app.tms.client import TmsClient, TmsClientFactory, backoff
from app.tms.errors import (
    EvalSessionExpired,
    TmsAuthError,
    TmsClientError,
    TmsDeadline,
    TmsNotFound,
    TmsRateLimited,
    TmsRejected,
    TmsTransient,
)
from app.tms.models import WriteResponse, canonical_json
from app.writeback import ledger
from app.writeback.keys import WriteBody, canonicalise, idempotency_key, payload_hash
from app.writeback.reads import write_body
from app.writeback.reconcile import Reconciler

log = logging.getLogger(__name__)

RETRY_SCHEDULE = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(minutes=60),
)  # offsets from the first attempt
READ_BEFORE_RETRY_AFTER = timedelta(minutes=30)  # T8: the TMS may have forgotten the key
INLINE_MAX_ATTEMPTS = 4
BACKGROUND_DEADLINE_S = 60.0
RECOVERY_IDLE_S = 90.0  # DEV-007: longer than any inline execution and the conversation lease
SETTLE_GRACE = timedelta(seconds=90)  # an inline caller applies its own result well within this
EARLY_TOLERANCE = timedelta(seconds=30)  # clock difference between a job's due time and this process
AFTER_RTO_CODE = "AFTER_RTO"

_FIXES = (Action.REATTEMPT, Action.ADDRESS, Action.PAYMENT_MODE)
_CLOSES_NDR = (Action.REATTEMPT, Action.RTO)


def next_retry(first_attempt_at: datetime, retry_round: int, now: datetime) -> datetime | None:
    """When background round ``retry_round`` (from 0) is due. None: the schedule is used up."""
    if retry_round >= len(RETRY_SCHEDULE):
        return None
    return max(first_attempt_at + RETRY_SCHEDULE[retry_round], now)


def _stored_result(w: WriteRow) -> WriteResult:
    match w.status:
        case WriteStatus.CONFIRMED:
            return Confirmed(w.replayed)
        case WriteStatus.RECONCILED:
            return Reconciled()
        case WriteStatus.REJECTED:
            return Rejected(w.reject_code or "UNKNOWN")
        case WriteStatus.FAILED:
            return Failed()
        case _:
            return Pending(w.next_retry_at)


def _is_final(w: WriteRow) -> bool:
    return w.status not in (WriteStatus.PENDING, WriteStatus.SENT)


class WriteBack:
    def __init__(
        self,
        db: Database,
        tms: TmsClientFactory,
        queue: JobQueue,
        recorder: Recorder,
        crypto: Crypto,
        clock: Clock,
        *,
        rng: random.Random | None = None,
    ) -> None:
        self._db = db
        self._tms = tms
        self._queue = queue
        self._recorder = recorder
        self._crypto = crypto
        self._clock = clock
        self._rng = rng or random.Random()
        self._writes = WriteRepo()
        self._shipments = ShipmentRepo()
        self._ndrs = NdrRepo()
        self._reconciler = Reconciler(db, crypto, clock)

    # ----- request -----

    async def request(
        self,
        tx: Tx,
        conv: ConversationRow,
        action: Action,
        payload: WriteBody | Mapping[str, Any] | None = None,
        *,
        source: Literal["agent", "human"],
        user_id: int | None = None,
    ) -> WriteHandle | Refused:
        """Runs in the caller's transaction, so the row commits together with the new state."""
        action = Action(action)
        body = canonicalise(action, payload)
        digest = payload_hash(body)
        ndr = await self._ndrs.get(tx, conv.tenant_ref, conv.ndr_id)
        shipment_status = await self._lock_shipment(tx, conv.tenant_ref, ndr.awb)
        write = NewWrite(
            id=new_ulid(),
            conversation_id=conv.id,
            tenant_ref=conv.tenant_ref,
            ndr_id=conv.ndr_id,
            awb=ndr.awb,
            action=action,
            payload=Sealed(blob=self._crypto.seal(canonical_json(body).decode())),
            payload_hash=digest,
            idempotency_key=idempotency_key(conv.id, action, body),
            key_ref="eval" if conv.channel == "eval" else "own",
            source=source,
            created_by=user_id,
        )
        for _ in range(2):  # the second pass follows a lost insert race
            verdict = ledger.evaluate(
                await self._writes.lock_for_shipment(tx, conv.tenant_ref, ndr.awb),
                ndr_id=conv.ndr_id,
                action=action,
                payload_hash=digest,
                shipment_status=shipment_status,
                source=source,
            )
            if isinstance(verdict, Refused):
                return await self._refuse(tx, write, verdict)
            if verdict is not None:
                return WriteHandle(verdict.id, action, verdict.idempotency_key, verdict.status, True)
            row = await self._writes.insert(tx, write)
            if row is not None:
                await self._timeline(
                    tx, row, TimelineType.WRITE_REQUESTED, source=source, payload_hash=digest
                )
                return WriteHandle(row.id, action, row.idempotency_key, row.status, False)
        return await self._refuse(tx, write, Refused("DUPLICATE"))

    async def _refuse(self, tx: Tx, write: NewWrite, refused: Refused) -> Refused:
        await self._recorder.timeline(
            tx,
            tenant_ref=write.tenant_ref,
            awb=write.awb,
            ndr_id=write.ndr_id,
            conversation_id=write.conversation_id,
            type=TimelineType.WRITE_REFUSED,
            source=Source(write.source),
            details={"action": write.action.value, "code": refused.reason},
        )
        return refused

    # ----- execute -----

    async def execute(
        self,
        write_id: str,
        *,
        deadline: Deadline,
        priority: Priority = Priority.P0,
        background: bool = False,
    ) -> WriteResult:
        """Never raises a TMS error. Writes are sent at P0; ``priority`` is for inline reads."""
        w = await self._load(write_id)
        if _is_final(w):
            return _stored_result(w)
        try:
            tms = self._tms.own() if w.key_ref == "own" else self._tms.for_eval(w.conversation_id)
        except EvalSessionExpired:
            return await self._schedule_next(w, background)
        read_priority = Priority.P3 if background else priority

        if w.action not in (Action.RTO, Action.OPT_OUT) and await self._after_rto(w):  # SD-19
            seen = False
            if w.attempts:  # it may have been applied before the RTO
                seen = await self._reconciler.check(w, tms=tms, priority=read_priority, deadline=deadline)
            if seen is None:
                return await self._schedule_next(w, background)
            if seen:
                return await self._settle(w, WriteStatus.RECONCILED, background)
            return await self._settle(w, WriteStatus.REJECTED, background, code=AFTER_RTO_CODE)

        if w.first_attempt_at and self._clock.now() - w.first_attempt_at > READ_BEFORE_RETRY_AFTER:
            seen = await self._reconciler.check(w, tms=tms, priority=read_priority, deadline=deadline)
            if seen is None:  # no blind retry
                return await self._schedule_next(w, background)
            if seen:
                return await self._settle(w, WriteStatus.RECONCILED, background)

        body = write_body(w, self._crypto)
        for attempt in range(1, INLINE_MAX_ATTEMPTS + 1):
            sent = await self._mark_sent(w)
            if sent is None:
                return _stored_result(await self._load(w.id))
            w = sent
            try:
                response = await self._send(tms, w, body, deadline)
            except TmsRejected as error:
                return await self._settle(w, WriteStatus.REJECTED, background, code=error.tms_code)
            except (TmsAuthError, TmsNotFound, TmsClientError) as error:
                return await self._settle(
                    w,
                    WriteStatus.REJECTED,
                    background,
                    code=error.code,
                    alert=AlertKind.TMS_WRITE_CLIENT_ERROR,
                )
            except TmsRateLimited as error:  # the next call waits in the limiter
                if deadline.fits(error.retry_after_s + 1):
                    continue
                break
            except (TmsTransient, TmsDeadline):
                delay = backoff(attempt, self._rng)
                if attempt < INLINE_MAX_ATTEMPTS and deadline.fits(delay + 1):
                    await self._clock.sleep(delay)
                    continue
                break
            else:
                return await self._settle(
                    w,
                    WriteStatus.CONFIRMED,
                    background,
                    replayed=response.replayed,
                    shipment_status=response.shipment.status if response.shipment else None,
                )

        if deadline.fits(2):  # the outcome is unknown: read the shipment
            if await self._reconciler.check(w, tms=tms, priority=read_priority, deadline=deadline):
                return await self._settle(w, WriteStatus.RECONCILED, background)
        return await self._schedule_next(w, background)

    async def _send(self, tms: TmsClient, w: WriteRow, body: WriteBody, deadline: Deadline) -> WriteResponse:
        key = w.idempotency_key
        match w.action:
            case Action.REATTEMPT:
                return await tms.reattempt(w.awb, body, idempotency_key=key, deadline=deadline)
            case Action.ADDRESS:
                return await tms.update_address(w.awb, body, idempotency_key=key, deadline=deadline)
            case Action.PAYMENT_MODE:
                return await tms.switch_prepaid(w.awb, idempotency_key=key, deadline=deadline)
            case Action.RTO:
                return await tms.rto(w.awb, body, idempotency_key=key, deadline=deadline)
            case Action.OPT_OUT:
                return await tms.opt_out(w.awb, idempotency_key=key, deadline=deadline)

    # ----- background -----

    async def resume(self, write_id: str) -> None:
        """The write_retry job (LLD 08 section 3.3, DEV-007: also a row left without a retry time)."""
        w = await self._load(write_id)
        if _is_final(w) or w.key_ref != "own":
            return
        if w.next_retry_at and w.next_retry_at - self._clock.now() > EARLY_TOLERANCE:
            return  # a later round is scheduled
        deadline = Deadline.after(self._clock, BACKGROUND_DEADLINE_S)
        await self.execute(write_id, deadline=deadline, priority=Priority.P0, background=True)

    async def recover(self, idle_s: float = RECOVERY_IDLE_S) -> int:
        """Gives a retry job to every unsettled write of our own key that has none. Returns how many."""
        added = 0
        async with self._db.tx() as tx:
            for w in await self._writes.unsettled_without_job(tx, idle_s):
                due = w.next_retry_at or self._clock.now()
                added += await self._enqueue_retry(tx, w, due, w.retry_round) is not None
        return added

    # ----- outcomes -----

    async def _schedule_next(self, w: WriteRow, background: bool) -> WriteResult:
        now = self._clock.now()
        if w.key_ref == "eval":  # no background retry [Arch 4.5]
            next_at, retry_round = None, w.retry_round
        elif w.next_retry_at and w.next_retry_at - now > EARLY_TOLERANCE:
            next_at, retry_round = w.next_retry_at, w.retry_round  # an extra attempt uses no round
        else:
            next_at = next_retry(w.first_attempt_at or now, w.retry_round, now)
            if next_at is None:
                return await self._settle(w, WriteStatus.FAILED, background, alert=AlertKind.WRITES_FAILED)
            retry_round = w.retry_round + 1
        async with self._db.tx() as tx:
            if await self._writes.schedule_retry(tx, w.id, next_at, retry_round):
                if next_at is not None:
                    await self._enqueue_retry(tx, w, next_at, retry_round)
                return Pending(next_at)
        return _stored_result(await self._load(w.id))

    async def _settle(
        self,
        w: WriteRow,
        status: WriteStatus,
        background: bool,
        *,
        code: str | None = None,
        replayed: bool = False,
        shipment_status: str | None = None,
        alert: AlertKind | None = None,
    ) -> WriteResult:
        """Everything that follows from a final status, in one transaction."""
        applied = status in ledger.APPLIED
        async with self._db.tx() as tx:
            await self._lock_shipment(tx, w.tenant_ref, w.awb)  # same lock order as request()
            if not await self._writes.settle(tx, w.id, status, reject_code=code, replayed=replayed):
                return _stored_result(await self._writes.get(tx, w.id))
            event = {
                WriteStatus.CONFIRMED: TimelineType.WRITE_REPLAYED
                if replayed
                else TimelineType.WRITE_CONFIRMED,
                WriteStatus.RECONCILED: TimelineType.WRITE_RECONCILED,
                WriteStatus.REJECTED: TimelineType.WRITE_REJECTED,
                WriteStatus.FAILED: TimelineType.WRITE_FAILED,
            }[status]
            await self._timeline(tx, w, event, **({"code": code} if code else {}))
            if shipment_status:
                await self._shipments.set_status(tx, w.tenant_ref, w.awb, shipment_status, self._clock.now())
            if applied and w.action in _CLOSES_NDR:
                await self._ndrs.mark_closed(tx, w.tenant_ref, w.ndr_id)
            if applied and w.action in _FIXES:
                await self._ndrs.set_handled_by_us(tx, w.tenant_ref, w.ndr_id)
            if alert:
                await self._recorder.raise_alert(tx, alert, {"write_id": w.id})
            if code in ("BAD_DATE", "BAD_SLOT"):  # our own checks had accepted it
                await self._recorder.raise_alert(tx, AlertKind.TMS_VALIDATION_MISMATCH, {"write_id": w.id})
            await self._recorder.notify(
                tx, WriteUpdated(conversation_id=w.conversation_id, write_id=w.id, status=status)
            )
            if w.key_ref == "own":
                # The conversation hears of the result even if the caller dies before applying it.
                now = self._clock.now()
                await self._queue.enqueue(
                    tx,
                    NewJob(
                        kind=JobKind.WRITE_SETTLED,
                        priority=Priority.P1,
                        due_at=now if background else now + SETTLE_GRACE,
                        conversation_id=w.conversation_id,
                        write_id=w.id,
                        dedupe_key=f"write_settled:{w.id}",
                    ),
                )
        log.info("write.settled", extra={"write_id": w.id, "status": status.value, "code": code})
        match status:
            case WriteStatus.CONFIRMED:
                return Confirmed(replayed)
            case WriteStatus.RECONCILED:
                return Reconciled()
            case WriteStatus.REJECTED:
                return Rejected(code or "UNKNOWN")
        return Failed()

    # ----- small steps -----

    async def _load(self, write_id: str) -> WriteRow:
        async with self._db.tx() as tx:
            return await self._writes.get(tx, write_id)

    async def _lock_shipment(self, tx: Tx, tenant_ref: str, awb: str) -> str | None:
        """Serialises requests and settlements of one shipment. Returns its last known status."""
        shipment = await self._shipments.lock(tx, tenant_ref, awb)
        return None if shipment is None else shipment.last_status

    async def _after_rto(self, w: WriteRow) -> bool:
        async with self._db.tx() as tx:
            status = await self._lock_shipment(tx, w.tenant_ref, w.awb)
            rows = await self._writes.lock_for_shipment(tx, w.tenant_ref, w.awb)
        return ledger.after_rto(rows, status)

    async def _mark_sent(self, w: WriteRow) -> WriteRow | None:
        async with self._db.tx() as tx:
            sent = await self._writes.mark_sent(tx, w.id)
            if sent is not None:
                await self._timeline(tx, sent, TimelineType.WRITE_ATTEMPT, attempt=sent.attempts)
        return sent

    async def _enqueue_retry(self, tx: Tx, w: WriteRow, due: datetime, retry_round: int) -> int | None:
        return await self._queue.enqueue(
            tx,
            NewJob(
                kind=JobKind.WRITE_RETRY,
                priority=Priority.P1,
                due_at=due,
                conversation_id=w.conversation_id,
                write_id=w.id,
                dedupe_key=f"write_retry:{w.id}:{retry_round}",
                max_attempts=2,
            ),
        )

    async def _timeline(
        self, tx: Tx, w: WriteRow, type: TimelineType, *, source: str | None = None, **details: Any
    ) -> None:
        await self._recorder.timeline(
            tx,
            tenant_ref=w.tenant_ref,
            awb=w.awb,
            ndr_id=w.ndr_id,
            conversation_id=w.conversation_id,
            write_id=w.id,
            type=type,
            source=Source(source or w.source),
            details={"write_id": w.id, "action": w.action.value, **details},
        )
