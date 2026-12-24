"""Reads of the timeline and of costs. Only the Recorder writes them."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.db.tx import Tx
from app.llm.types import CostRange


class TimelineRow(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int
    tenant_ref: str
    awb: str
    ndr_id: str | None
    conversation_id: str | None
    write_id: str | None
    type: str
    source: str
    at: datetime
    details: dict[str, Any]


class TimelineRepo:
    async def knows_awb(self, tx: Tx, awb: str) -> bool:
        """Whether any tenant has this shipment (console timeline 404)."""
        return await tx.fetchval("SELECT EXISTS (SELECT 1 FROM shipment WHERE awb = $1)", awb)

    async def list_for_awb(
        self, tx: Tx, tenant_ref: str | None, awb: str, *, after_id: int = 0, limit: int = 100
    ) -> list[TimelineRow]:
        """Oldest first. tenant_ref None: every tenant (the console sees all)."""
        records = await tx.fetch(
            "SELECT * FROM timeline_event WHERE ($1::text IS NULL OR tenant_ref = $1) AND awb = $2 "
            "AND id > $3 ORDER BY id LIMIT $4",
            tenant_ref,
            awb,
            after_id,
            limit,
        )
        return [TimelineRow.model_validate(dict(r)) for r in records]

    async def list_for_conversation(self, tx: Tx, conversation_id: str) -> list[TimelineRow]:
        records = await tx.fetch(
            "SELECT * FROM timeline_event WHERE conversation_id = $1 ORDER BY id", conversation_id
        )
        return [TimelineRow.model_validate(dict(r)) for r in records]


class CostRepo:
    async def totals(self, tx: Tx, conversation_ids: Sequence[str]) -> dict[str, CostRange | None]:
        """USD per conversation with cost records. None when any of its records is unpriced."""
        records = await tx.fetch(
            "SELECT conversation_id, count(*) = count(cost_usd_low) AS priced, "
            "sum(cost_usd_low) AS low, sum(cost_usd_high) AS high "
            "FROM cost_record WHERE conversation_id = ANY($1::text[]) GROUP BY conversation_id",
            list(conversation_ids),
        )
        return {
            r["conversation_id"]: CostRange(r["low"], r["high"]) if r["priced"] else None for r in records
        }
