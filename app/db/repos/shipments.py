"""Shipments and NDR events (LLD 03 sections 3.4 to 3.8)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.records import NdrRow, NewNdr, ShipmentRow
from app.db.errors import NotFound
from app.db.tx import Tx, affected

_COLUMNS = "*, address_enc AS address"


def _row(record: Any) -> NdrRow | None:
    return None if record is None else NdrRow.model_validate(dict(record))


@dataclass(frozen=True)
class SeenNdr:
    ndr_id: str
    open: bool
    marked: bool  # seen by the poller, not only by the eval hooks


@dataclass(frozen=True)
class UnseenNdr:
    ndr_id: str
    awb: str


class ShipmentRepo:
    async def ensure(self, tx: Tx, tenant_ref: str, awb: str) -> None:
        await tx.execute(
            "INSERT INTO shipment (tenant_ref, awb) VALUES ($1, $2) ON CONFLICT DO NOTHING", tenant_ref, awb
        )

    async def get(self, tx: Tx, tenant_ref: str, awb: str) -> ShipmentRow | None:
        record = await tx.fetchrow(
            "SELECT * FROM shipment WHERE tenant_ref = $1 AND awb = $2", tenant_ref, awb
        )
        return None if record is None else ShipmentRow.model_validate(dict(record))

    async def lock(self, tx: Tx, tenant_ref: str, awb: str) -> ShipmentRow | None:
        """The row, locked until the transaction ends. Inserts that reference it are not blocked."""
        record = await tx.fetchrow(
            "SELECT * FROM shipment WHERE tenant_ref = $1 AND awb = $2 FOR NO KEY UPDATE", tenant_ref, awb
        )
        return None if record is None else ShipmentRow.model_validate(dict(record))

    async def set_status(self, tx: Tx, tenant_ref: str, awb: str, status: str, at: datetime) -> None:
        """Keeps the newer status."""
        await tx.execute(
            "UPDATE shipment SET last_status = $3, status_at = $4 "
            "WHERE tenant_ref = $1 AND awb = $2 AND (status_at IS NULL OR status_at <= $4)",
            tenant_ref,
            awb,
            status,
            at,
        )


class NdrRepo:
    async def upsert(
        self, tx: Tx, ndr: NewNdr, *, mark: int | None = None, at: datetime | None = None
    ) -> bool:
        """True when first seen now. The facts of a known NDR stay.

        The poller passes its ``mark`` (the sweep number) and its own time. The eval hooks pass
        neither, so the poller does not take their row for one it has seen (LLD 03 §1).
        The shipment and the contact must exist.
        """
        return await tx.fetchval(
            "INSERT INTO ndr_event AS n (tenant_ref, ndr_id, awb, brand, reason_code, courier_remark, "
            "attempt_no, attempted_at, payment_mode, cod_amount, contact_id, address_enc, items, "
            "first_contact_deadline, is_new, tms_status, feed_sweep_id, first_seen_at, last_seen_open_at, "
            "closed_seen_at) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17, coalesce($18, now()), "
            "CASE WHEN $16 = 'open' THEN coalesce($18, now()) END, CASE WHEN $16 = 'closed' THEN $18 END) "
            "ON CONFLICT (tenant_ref, ndr_id) DO UPDATE SET last_seen_open_at = "
            "coalesce(excluded.last_seen_open_at, n.last_seen_open_at), "
            "feed_sweep_id = coalesce(excluded.feed_sweep_id, n.feed_sweep_id) "
            "RETURNING (xmax = 0)",
            ndr.tenant_ref,
            ndr.ndr_id,
            ndr.awb,
            ndr.brand,
            ndr.reason_code,
            ndr.courier_remark,
            ndr.attempt_no,
            ndr.attempted_at,
            ndr.payment_mode,
            ndr.cod_amount,
            ndr.contact_id,
            ndr.address.blob,
            ndr.items,
            ndr.first_contact_deadline,
            ndr.is_new,
            ndr.tms_status,
            mark,
            at,
        )

    async def get(self, tx: Tx, tenant_ref: str, ndr_id: str) -> NdrRow:
        row = _row(
            await tx.fetchrow(
                f"SELECT {_COLUMNS} FROM ndr_event WHERE tenant_ref = $1 AND ndr_id = $2", tenant_ref, ndr_id
            )
        )
        if row is None:
            raise NotFound("NDR not found")
        return row

    async def get_many(self, tx: Tx, keys: Sequence[tuple[str, str]]) -> dict[tuple[str, str], NdrRow]:
        """By ``(tenant_ref, ndr_id)``."""
        records = await tx.fetch(
            f"SELECT {_COLUMNS} FROM ndr_event WHERE (tenant_ref, ndr_id) IN "
            "(SELECT * FROM unnest($1::text[], $2::text[]))",
            [k[0] for k in keys],
            [k[1] for k in keys],
        )
        return {(r["tenant_ref"], r["ndr_id"]): _row(r) for r in records}

    async def seen(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str]) -> list[SeenNdr]:
        """The ones of these that we store."""
        records = await tx.fetch(
            "SELECT ndr_id, tms_status = 'open' AS open, feed_sweep_id IS NOT NULL AS marked "
            "FROM ndr_event WHERE tenant_ref = $1 AND ndr_id = ANY($2::text[])",
            tenant_ref,
            list(ndr_ids),
        )
        return [SeenNdr(**dict(r)) for r in records]

    async def seen_open(
        self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str], mark: int, at: datetime
    ) -> None:
        """The open list or a lookup showed these. One that we had as closed is open again."""
        await tx.execute(
            "UPDATE ndr_event SET tms_status = 'open', closed_seen_at = NULL, last_seen_open_at = $4, "
            "first_seen_at = CASE WHEN feed_sweep_id IS NULL THEN $4 ELSE first_seen_at END, "
            "feed_sweep_id = $3 WHERE tenant_ref = $1 AND ndr_id = ANY($2::text[])",
            tenant_ref,
            list(ndr_ids),
            mark,
            at,
        )

    async def unseen(self, tx: Tx, tenant_ref: str, sweep_id: int) -> list[UnseenNdr]:
        """Open NDRs that this sweep did not see, the longest unseen first."""
        records = await tx.fetch(
            "SELECT ndr_id, awb FROM ndr_event WHERE tenant_ref = $1 AND tms_status = 'open' "
            "AND feed_sweep_id < $2 ORDER BY feed_sweep_id, first_seen_at, ndr_id",
            tenant_ref,
            sweep_id,
        )
        return [UnseenNdr(**dict(r)) for r in records]

    async def any_seen_by(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str], by: datetime) -> bool:
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM ndr_event WHERE tenant_ref = $1 AND ndr_id = ANY($2::text[]) "
            "AND feed_sweep_id IS NOT NULL AND first_seen_at <= $3)",
            tenant_ref,
            list(ndr_ids),
            by,
        )

    async def mark_closed(self, tx: Tx, tenant_ref: str, ndr_id: str, at: datetime) -> bool:
        """True when it was open. Only the poller calls this (T32)."""
        tag = await tx.execute(
            "UPDATE ndr_event SET tms_status = 'closed', closed_seen_at = $3 "
            "WHERE tenant_ref = $1 AND ndr_id = $2 AND tms_status = 'open'",
            tenant_ref,
            ndr_id,
            at,
        )
        return affected(tag) == 1

    async def set_handled_by_us(self, tx: Tx, tenant_ref: str, ndr_id: str, handled: bool = True) -> None:
        await tx.execute(
            "UPDATE ndr_event SET handled_by_us = $3 WHERE tenant_ref = $1 AND ndr_id = $2",
            tenant_ref,
            ndr_id,
            handled,
        )
