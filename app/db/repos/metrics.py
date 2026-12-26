"""The metric queries (LLD 10 section 3.6). All figures come from our own tables.

The window is ``conversation.opened_at`` in ``[start, end)``. Times are in seconds. ``open_ndrs`` is the
one figure that ignores the window: it counts what is open now.
"""

from datetime import datetime
from typing import Any

from app.db.tx import Tx

RESOLVED = (
    "rescued_reattempt",
    "rescued_address",
    "rescued_prepaid",
    "rto",
    "opted_out",
    "abuse_closed",
    "off_topic_closed",  # SD-62
    "closed_in_tms",
)
RESCUED = ("rescued_reattempt", "rescued_address", "rescued_prepaid")

# $1 start, $2 end, $3 brand or null, $4 channel or null
_BASE = (
    "WITH base AS (SELECT c.id, c.outcome, c.outcome_reason, c.first_contact_at, c.resolved_at, "
    "n.is_new, n.attempted_at FROM conversation c "
    "JOIN ndr_event n ON n.tenant_ref = c.tenant_ref AND n.ndr_id = c.ndr_id "
    "WHERE c.opened_at >= $1 AND c.opened_at < $2 AND ($3::text IS NULL OR n.brand = $3) "
    "AND ($4::text IS NULL OR c.channel = $4)) "
)


def _seconds(later: str, earlier: str) -> str:
    return f"extract(epoch FROM {later} - {earlier})::float8"


def _percentile(fraction: float, later: str, earlier: str, where: str) -> str:
    return f"percentile_cont({fraction}) WITHIN GROUP (ORDER BY {_seconds(later, earlier)}) FILTER ({where})"


class MetricsRepo:
    async def summary(
        self, tx: Tx, start: datetime, end: datetime, brand: str | None, channel: str | None
    ) -> dict[str, Any]:
        first = ("first_contact_at", "attempted_at")
        new = "WHERE is_new AND first_contact_at IS NOT NULL"
        backlog = "WHERE NOT is_new AND first_contact_at IS NOT NULL"
        done = "WHERE outcome = ANY($5::text[]) AND resolved_at IS NOT NULL"
        from_contact = ("resolved_at", "first_contact_at", f"{done} AND first_contact_at IS NOT NULL")
        record = await tx.fetchrow(
            _BASE + "SELECT count(*) AS attempted, "
            "count(first_contact_at) AS contacted, "
            "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM message m WHERE m.conversation_id = base.id "
            "AND m.direction = 'in')) AS replied, "
            "count(*) FILTER (WHERE outcome = ANY($5::text[])) AS resolved, "
            "count(*) FILTER (WHERE outcome = ANY($6::text[])) AS rescued, "
            f"{_percentile(0.5, *first, new)} AS new_p50, "
            f"{_percentile(0.9, *first, new)} AS new_p90, "
            f"count(*) FILTER ({new}) AS new_contacted, "
            f"count(*) FILTER ({new} AND first_contact_at - attempted_at <= interval '30 minutes') "
            "AS new_within_30, "
            f"{_percentile(0.5, *first, backlog)} AS backlog_p50, "
            f"{_percentile(0.5, *from_contact)}"
            " AS resolve_p50, "
            f"{_percentile(0.9, *from_contact)}"
            " AS resolve_p90, "
            f"{_percentile(0.5, 'resolved_at', 'attempted_at', done)} AS from_attempt_p50 "
            "FROM base",
            start,
            end,
            brand,
            channel,
            list(RESOLVED),
            list(RESCUED),
        )
        return dict(record)

    async def open_ndrs(self, tx: Tx, brand: str | None, channel: str | None) -> int:
        """NDRs open in the TMS that we have not handled yet, now (SD-55). ``channel`` is that of any of
        the NDR's conversations."""
        return await tx.fetchval(
            "SELECT count(*) FROM ndr_event n WHERE n.tms_status = 'open' AND NOT n.handled_by_us "
            "AND ($1::text IS NULL OR n.brand = $1) AND ($2::text IS NULL OR EXISTS (SELECT 1 "
            "FROM conversation c WHERE c.tenant_ref = n.tenant_ref AND c.ndr_id = n.ndr_id "
            "AND c.channel = $2))",
            brand,
            channel,
        )

    async def outcomes(
        self, tx: Tx, start: datetime, end: datetime, brand: str | None, channel: str | None
    ) -> list[tuple[str, str | None, int]]:
        """``(outcome, outcome_reason, count)`` of the conversations that have an outcome."""
        records = await tx.fetch(
            _BASE + "SELECT outcome, outcome_reason, count(*) AS n FROM base WHERE outcome IS NOT NULL "
            "GROUP BY outcome, outcome_reason",
            start,
            end,
            brand,
            channel,
        )
        return [(r["outcome"], r["outcome_reason"], r["n"]) for r in records]

    async def costs(
        self, tx: Tx, start: datetime, end: datetime, brand: str | None, channel: str | None
    ) -> dict[str, Any]:
        """Sums of the priced records, and how many records have no price."""
        record = await tx.fetchrow(
            _BASE + "SELECT coalesce(sum(r.cost_usd_low), 0) AS total_low, "
            "coalesce(sum(r.cost_usd_high), 0) AS total_high, "
            "coalesce(sum(r.cost_usd_low) FILTER (WHERE base.outcome = ANY($5::text[])), 0) "
            "AS rescued_low, "
            "coalesce(sum(r.cost_usd_high) FILTER (WHERE base.outcome = ANY($5::text[])), 0) "
            "AS rescued_high, "
            "count(*) FILTER (WHERE r.cost_usd_low IS NULL) AS unpriced "
            "FROM base JOIN cost_record r ON r.conversation_id = base.id",
            start,
            end,
            brand,
            channel,
            list(RESCUED),
        )
        return dict(record)
