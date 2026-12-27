"""Poll state, one row per tenant, and the feed records that could not be used (LLD 03)."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.core.crypto import Crypto
from app.core.records import PollStateRow
from app.db.tx import Tx, affected


def _json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True)


class PollStateRepo:
    async def get(self, tx: Tx, tenant_ref: str) -> PollStateRow:
        return self._row(
            tenant_ref, await tx.fetchrow("SELECT * FROM poll_state WHERE tenant_ref = $1", tenant_ref)
        )

    async def lock(self, tx: Tx, tenant_ref: str) -> PollStateRow:
        """The state, held until the transaction ends. The row is created when there is none."""
        await tx.execute("INSERT INTO poll_state (tenant_ref) VALUES ($1) ON CONFLICT DO NOTHING", tenant_ref)
        return self._row(
            tenant_ref,
            await tx.fetchrow("SELECT * FROM poll_state WHERE tenant_ref = $1 FOR UPDATE", tenant_ref),
        )

    async def update(self, tx: Tx, tenant_ref: str, **values: Any) -> None:
        """Only after ``lock``, in the same transaction."""
        unknown = values.keys() - PollStateRow.model_fields.keys()
        if unknown:
            raise ValueError(f"not a poll_state column: {sorted(unknown)}")
        assignments = ", ".join(f"{name} = ${i}" for i, name in enumerate(values, 2))
        await tx.execute(
            f"UPDATE poll_state SET {assignments}, updated_at = now() WHERE tenant_ref = $1",
            tenant_ref,
            *values.values(),
        )

    @staticmethod
    def _row(tenant_ref: str, record: Any) -> PollStateRow:
        return PollStateRow.model_validate({"tenant_ref": tenant_ref} | dict(record or {}))


class ParkedItemRepo:
    """``feed_item_parked`` (LLD 01 §1.11). The record itself is only ever stored sealed."""

    def __init__(self, crypto: Crypto) -> None:
        self._crypto = crypto

    def key(self, ndr_id: str | None, payload: Any) -> bytes:
        """The NDR id identifies a record. One without a readable id is identified by all of it."""
        return self._crypto.lookup_hash(_json(payload) if ndr_id is None else ndr_id)

    async def park(
        self, tx: Tx, tenant_ref: str, ndr_id: str | None, *, reason: str, payload: Any, at: datetime
    ) -> bool:
        """Insert or refresh. True when it was not parked before."""
        return await tx.fetchval(
            "INSERT INTO feed_item_parked "
            "(tenant_ref, item_key, ndr_id, reason, payload_enc, first_seen_at, last_seen_at) "
            "VALUES ($1,$2,$3,$4,$5,$6,$6) ON CONFLICT (tenant_ref, item_key) DO UPDATE SET "
            "reason = excluded.reason, payload_enc = excluded.payload_enc, "
            "last_seen_at = excluded.last_seen_at RETURNING first_seen_at = last_seen_at",
            tenant_ref,
            self.key(ndr_id, payload),
            ndr_id,
            reason,
            self._crypto.seal(_json(payload)),
            at,
        )

    async def known(self, tx: Tx, tenant_ref: str, keys: Sequence[bytes]) -> set[bytes]:
        records = await tx.fetch(
            "SELECT item_key FROM feed_item_parked WHERE tenant_ref = $1 AND item_key = ANY($2::bytea[])",
            tenant_ref,
            list(keys),
        )
        return {bytes(r["item_key"]) for r in records}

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
