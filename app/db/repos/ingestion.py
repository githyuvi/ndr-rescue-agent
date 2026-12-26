"""Poll state, one row per tenant, and the feed records that could not be used (LLD 03)."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.core.crypto import Crypto
from app.core.records import PollStateRow
from app.db.tx import Tx, affected

_FIELDS = tuple(name for name in PollStateRow.model_fields if name != "updated_at")


class PollStateRepo:
    async def get(self, tx: Tx, tenant_ref: str) -> PollStateRow | None:
        record = await tx.fetchrow("SELECT * FROM poll_state WHERE tenant_ref = $1", tenant_ref)
        return None if record is None else PollStateRow.model_validate(dict(record))

    async def save(self, tx: Tx, state: PollStateRow) -> None:
        """Insert or replace the whole row."""
        columns = ", ".join(_FIELDS)
        marks = ", ".join(f"${i}" for i in range(1, len(_FIELDS) + 1))
        updates = ", ".join(f"{name} = excluded.{name}" for name in _FIELDS[1:])
        await tx.execute(
            f"INSERT INTO poll_state ({columns}) VALUES ({marks}) "
            f"ON CONFLICT (tenant_ref) DO UPDATE SET {updates}, updated_at = now()",
            *[getattr(state, name) for name in _FIELDS],
        )


class ParkedItemRepo:
    """``feed_item_parked`` (LLD 01 §1.11). The record itself is only ever stored sealed."""

    def __init__(self, crypto: Crypto) -> None:
        self._crypto = crypto

    async def park(
        self, tx: Tx, tenant_ref: str, ndr_id: str | None, *, reason: str, payload: Any, at: datetime
    ) -> bool:
        """Insert or refresh. True when it was not parked before."""
        record = json.dumps(payload, sort_keys=True)
        return await tx.fetchval(
            "INSERT INTO feed_item_parked "
            "(tenant_ref, item_key, ndr_id, reason, payload_enc, first_seen_at, last_seen_at) "
            "VALUES ($1,$2,$3,$4,$5,$6,$6) ON CONFLICT (tenant_ref, item_key) DO UPDATE SET "
            "reason = excluded.reason, payload_enc = excluded.payload_enc, "
            "last_seen_at = excluded.last_seen_at RETURNING first_seen_at = last_seen_at",
            tenant_ref,
            self._crypto.lookup_hash(record if ndr_id is None else ndr_id),
            ndr_id,
            reason,
            self._crypto.seal(record),
            at,
        )

    async def known(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str]) -> set[str]:
        records = await tx.fetch(
            "SELECT ndr_id FROM feed_item_parked "
            "WHERE tenant_ref = $1 AND item_key = ANY($2::bytea[]) AND ndr_id IS NOT NULL",
            tenant_ref,
            [self._crypto.lookup_hash(i) for i in ndr_ids],
        )
        return {r["ndr_id"] for r in records}

    async def remove(self, tx: Tx, tenant_ref: str, ndr_ids: Sequence[str]) -> int:
        """These NDRs are stored now."""
        tag = await tx.execute(
            "DELETE FROM feed_item_parked WHERE tenant_ref = $1 AND item_key = ANY($2::bytea[])",
            tenant_ref,
            [self._crypto.lookup_hash(i) for i in ndr_ids],
        )
        return affected(tag)

    async def seen_since(
        self, tx: Tx, tenant_ref: str, since: datetime, limit: int = 20
    ) -> tuple[int, list[str]]:
        """How many the feed still showed since then, and the first NDR ids of them."""
        records = await tx.fetch(
            "SELECT ndr_id FROM feed_item_parked WHERE tenant_ref = $1 AND last_seen_at >= $2 "
            "ORDER BY first_seen_at, ndr_id",
            tenant_ref,
            since,
        )
        return len(records), [r["ndr_id"] for r in records if r["ndr_id"] is not None][:limit]
