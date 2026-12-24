"""The only writer of timeline_event, cost_record and pg_notify (HLD section 2.1, LLD 01 section 2.2)."""

from collections.abc import Mapping
from typing import Any

from app.core.enums import AlertKind, Source, TimelineType
from app.db.repos.ops import AlertRepo
from app.db.tx import Tx
from app.llm.types import CostRange
from app.recorder.details import check_details
from app.recorder.events import AlertChanged, ChangeEvent


class Recorder:
    def __init__(self, alerts: AlertRepo | None = None) -> None:
        self._alerts = alerts or AlertRepo()

    async def timeline(
        self,
        tx: Tx,
        *,
        tenant_ref: str,
        awb: str,
        type: TimelineType,
        source: Source,
        details: Mapping[str, Any] | None = None,
        ndr_id: str | None = None,
        conversation_id: str | None = None,
        write_id: str | None = None,
    ) -> None:
        """Raises UnmaskedDetail, which rolls back the caller's transaction."""
        checked = check_details(details)
        await tx.execute(
            "INSERT INTO timeline_event (tenant_ref, awb, ndr_id, conversation_id, write_id, type, source, "
            "details) VALUES ($1,$2,$3,$4,$5,$6,$7,$8)",
            tenant_ref,
            awb,
            ndr_id,
            conversation_id,
            write_id,
            TimelineType(type),
            Source(source),
            checked,
        )

    async def cost(
        self,
        tx: Tx,
        *,
        conversation_id: str,
        units: Mapping[str, int | str],
        cost: CostRange,
        latency_ms: int | None,
    ) -> None:
        """Records one LLM call. ``units``: provider, model, input, output, cache_hit (token counts).

        ``cost`` is in US dollars, from the model's own pricing module.
        """
        await tx.execute(
            "INSERT INTO cost_record (conversation_id, component, units, cost_usd_low, cost_usd_high, "
            "latency_ms) VALUES ($1,'llm',$2,$3,$4,$5)",
            conversation_id,
            check_details(units),
            cost.low,
            cost.high,
            latency_ms,
        )

    async def notify(self, tx: Tx, event: ChangeEvent) -> None:
        """PostgreSQL delivers it only if the transaction commits."""
        await tx.execute("SELECT pg_notify($1, $2)", event.channel, event.payload())

    async def raise_alert(
        self, tx: Tx, kind: AlertKind, detail: Mapping[str, int | str] | None = None
    ) -> None:
        """``detail``: ids and counts only. Notifies only when the alert was not already active."""
        kind = AlertKind(kind)
        if await self._alerts.raise_(tx, kind, check_details(detail)):
            await self.notify(tx, AlertChanged(type="alert.raised", kind=kind))

    async def clear_alert(self, tx: Tx, kind: AlertKind) -> None:
        kind = AlertKind(kind)
        if await self._alerts.clear(tx, kind):
            await self.notify(tx, AlertChanged(type="alert.cleared", kind=kind))
