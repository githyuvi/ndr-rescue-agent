"""The write_action outbox. Only app.writeback may import this module (I5, LLD 08)."""

from datetime import datetime
from typing import Any

from app.core.enums import WriteStatus
from app.core.records import NewWrite, WriteRow
from app.db.errors import NotFound
from app.db.tx import Tx, affected

_COLUMNS = "*, payload_enc AS payload"
_UNSETTLED = "status IN ('pending','sent')"


def _row(record: Any) -> WriteRow | None:
    return None if record is None else WriteRow.model_validate(dict(record))


class WriteRepo:
    async def insert(self, tx: Tx, w: NewWrite) -> WriteRow | None:
        """A pending row. None when the ledger index (L1) already has one for this NDR and action;
        the transaction stays usable, so the caller can read again and apply L5."""
        return _row(
            await tx.fetchrow(
                "INSERT INTO write_action (id, conversation_id, tenant_ref, ndr_id, awb, action, "
                "payload_enc, payload_hash, idempotency_key, key_ref, source, created_by, status) "
                "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,'pending') "
                "ON CONFLICT (tenant_ref, ndr_id, action) "
                "WHERE status IN ('pending','sent','confirmed','reconciled') "
                f"DO NOTHING RETURNING {_COLUMNS}",
                w.id,
                w.conversation_id,
                w.tenant_ref,
                w.ndr_id,
                w.awb,
                w.action,
                w.payload.blob,
                w.payload_hash,
                w.idempotency_key,
                w.key_ref,
                w.source,
                w.created_by,
            )
        )

    async def get(self, tx: Tx, write_id: str) -> WriteRow:
        row = _row(await tx.fetchrow(f"SELECT {_COLUMNS} FROM write_action WHERE id = $1", write_id))
        if row is None:
            raise NotFound("write not found")
        return row

    async def lock_for_shipment(self, tx: Tx, tenant_ref: str, awb: str) -> list[WriteRow]:
        """All rows of the shipment, FOR UPDATE, oldest first."""
        records = await tx.fetch(
            f"SELECT {_COLUMNS} FROM write_action WHERE tenant_ref = $1 AND awb = $2 "
            "ORDER BY created_at, id FOR UPDATE",
            tenant_ref,
            awb,
        )
        return [_row(r) for r in records]

    async def list_for_conversation(self, tx: Tx, conversation_id: str) -> list[WriteRow]:
        records = await tx.fetch(
            f"SELECT {_COLUMNS} FROM write_action WHERE conversation_id = $1 ORDER BY created_at, id",
            conversation_id,
        )
        return [_row(r) for r in records]

    async def mark_sent(self, tx: Tx, write_id: str) -> WriteRow | None:
        """Before each TMS call: status 'sent', one more attempt. None when already settled."""
        return _row(
            await tx.fetchrow(
                "UPDATE write_action SET status = 'sent', attempts = attempts + 1, last_attempt_at = now(), "
                "first_attempt_at = coalesce(first_attempt_at, now()) "
                f"WHERE id = $1 AND {_UNSETTLED} RETURNING {_COLUMNS}",
                write_id,
            )
        )

    async def settle(
        self,
        tx: Tx,
        write_id: str,
        status: WriteStatus,
        *,
        reject_code: str | None = None,
        replayed: bool = False,
    ) -> bool:
        """A final status. False when it was already final."""
        if status in (WriteStatus.PENDING, WriteStatus.SENT):
            raise ValueError("not a final status")
        tag = await tx.execute(
            "UPDATE write_action SET status = $2, reject_code = $3, replayed = $4, settled_at = now(), "
            f"next_retry_at = NULL WHERE id = $1 AND {_UNSETTLED}",
            write_id,
            status,
            reject_code,
            replayed,
        )
        return affected(tag) == 1

    async def schedule_retry(
        self, tx: Tx, write_id: str, next_retry_at: datetime | None, retry_round: int
    ) -> bool:
        """Back to 'pending'. next_retry_at None means no background retry."""
        tag = await tx.execute(
            "UPDATE write_action SET status = 'pending', next_retry_at = $2, retry_round = $3 "
            f"WHERE id = $1 AND {_UNSETTLED}",
            write_id,
            next_retry_at,
            retry_round,
        )
        return affected(tag) == 1

    async def unsettled_without_job(self, tx: Tx, idle_s: float = 90) -> list[WriteRow]:
        """Recovery (LLD 04 section 3.5, DEV-007): our own key, pending or sent, with no active retry job,
        and either a retry time set, or idle for ``idle_s``."""
        records = await tx.fetch(
            f"SELECT {_COLUMNS} FROM write_action w WHERE w.{_UNSETTLED} AND w.key_ref = 'own' "
            "AND (w.next_retry_at IS NOT NULL OR "
            "coalesce(w.last_attempt_at, w.created_at) < now() - make_interval(secs => $1)) "
            "AND NOT EXISTS (SELECT 1 FROM job j WHERE j.write_id = w.id AND j.kind = 'write_retry' "
            "AND j.status IN ('queued','running')) ORDER BY w.created_at, w.id",
            float(idle_s),
        )
        return [_row(r) for r in records]
