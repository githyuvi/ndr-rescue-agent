"""Shipments and NDR events (LLD 03 sections 3.4 to 3.8)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.core.records import NdrRow, NewNdr, ShipmentRow
from app.db.errors import NotFound
from app.db.tx import Tx, affected

_COLUMNS = "*, address_enc AS address"


def _row(record: Any) -> NdrRow | None:
    return None if record is None else NdrRow.model_validate(dict(record))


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
    async def upsert(self, tx: Tx, ndr: NewNdr) -> bool:
        """True when first seen now. A known NDR only gets last_seen_open_at; its facts stay.

        The shipment and the contact must exist.
        """
        return await tx.fetchval(
            "INSERT INTO ndr_event (tenant_ref, ndr_id, ndr_seq, awb, brand, reason_code, courier_remark, "
            "attempt_no, attempted_at, payment_mode, cod_amount, contact_id, address_enc, items, "
            "first_contact_deadline, is_new, tms_status, last_seen_open_at) "
            "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17, "
            "CASE WHEN $17 = 'open' THEN now() END) "
            "ON CONFLICT (tenant_ref, ndr_id) DO UPDATE SET last_seen_open_at = "
            "CASE WHEN excluded.tms_status = 'open' THEN now() ELSE ndr_event.last_seen_open_at END "
            "RETURNING (xmax = 0)",
            ndr.tenant_ref,
            ndr.ndr_id,
            ndr.ndr_seq,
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

    async def existing_ids(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str]) -> set[str]:
        records = await tx.fetch(
            "SELECT ndr_id FROM ndr_event WHERE tenant_ref = $1 AND ndr_id = ANY($2::text[])",
            tenant_ref,
            list(ndr_ids),
        )
        return {r["ndr_id"] for r in records}

    async def touch_open(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str]) -> None:
        """The feed or a lookup showed these as open just now."""
        await tx.execute(
            "UPDATE ndr_event SET last_seen_open_at = now() "
            "WHERE tenant_ref = $1 AND ndr_id = ANY($2::text[])",
            tenant_ref,
            list(ndr_ids),
        )

    async def count_open(self, tx: Tx, tenant_ref: str) -> int:
        return await tx.fetchval(
            "SELECT count(*) FROM ndr_event WHERE tenant_ref = $1 AND tms_status = 'open'", tenant_ref
        )

    async def mark_closed(self, tx: Tx, tenant_ref: str, ndr_id: str) -> bool:
        """True when it was open."""
        tag = await tx.execute(
            "UPDATE ndr_event SET tms_status = 'closed', closed_seen_at = now() "
            "WHERE tenant_ref = $1 AND ndr_id = $2 AND tms_status = 'open'",
            tenant_ref,
            ndr_id,
        )
        return affected(tag) == 1

    async def set_handled_by_us(self, tx: Tx, tenant_ref: str, ndr_id: str, handled: bool = True) -> None:
        await tx.execute(
            "UPDATE ndr_event SET handled_by_us = $3 WHERE tenant_ref = $1 AND ndr_id = $2",
            tenant_ref,
            ndr_id,
            handled,
        )

    async def sweep_candidates(
        self, tx: Tx, tenant_ref: str, seen_before: datetime, limit: int = 20
    ) -> list[NdrRow]:
        """Open NDRs not seen in this cycle, without a closed conversation, oldest first."""
        records = await tx.fetch(
            f"SELECT {_COLUMNS} FROM ndr_event n WHERE n.tenant_ref = $1 AND n.tms_status = 'open' "
            "AND (n.last_seen_open_at IS NULL OR n.last_seen_open_at < $2) AND NOT EXISTS "
            "(SELECT 1 FROM conversation c WHERE c.tenant_ref = n.tenant_ref AND c.ndr_id = n.ndr_id "
            "AND c.state = 'CLOSED') ORDER BY n.last_seen_open_at NULLS FIRST, n.ndr_seq LIMIT $3",
            tenant_ref,
            seen_before,
            limit,
        )
        return [_row(r) for r in records]
