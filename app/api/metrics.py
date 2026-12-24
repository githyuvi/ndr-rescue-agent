"""``GET /api/metrics`` (LLD 10 section 3.6, HLD section 4.4).

Definitions: SD-01 to SD-03, SD-06, SD-23, SD-31. Times are in seconds, percentages 0 to 100.
"""

from collections.abc import Awaitable, Callable
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.config import Settings
from app.core.clock import IST, Clock
from app.core.errors import AppError
from app.db.pool import Database
from app.db.repos.metrics import MetricsRepo
from app.db.tx import Tx

CACHE_TTL_S = 5.0
CACHE_SIZE = 256
CHANNELS = ("webchat", "eval")
_OUTCOMES = (
    "rescued_reattempt",
    "rescued_address",
    "rescued_prepaid",
    "rto",
    "opted_out",
    "abuse_closed",
    "closed_in_tms",
)

RequireOps = Callable[[Request], Awaitable[Any]]


class BadRange(AppError):
    code = "BAD_RANGE"
    http_status = 400


def parse_moment(value: str | None) -> datetime:
    """An ISO date or date-time. Without an offset it is India time; a date is its midnight."""
    if not value:
        raise BadRange("from and to are required")
    try:
        if len(value) == 10:
            moment = datetime.combine(date.fromisoformat(value), time(), IST)
        else:
            moment = datetime.fromisoformat(value)
    except ValueError:
        raise BadRange("from and to must be ISO dates or date-times") from None
    if not 1970 <= moment.year <= 9000:  # the ends of the calendar overflow when converted to UTC
        raise BadRange("from and to are out of range")
    return moment if moment.tzinfo else moment.replace(tzinfo=IST)


def _ratio(part: Decimal | int, whole: int) -> float | None:
    return None if whole == 0 else round(float(part) / whole, 4)


def _by_outcome(rows: list[tuple[str, str | None, int]]) -> dict[str, Any]:
    result: dict[str, Any] = dict.fromkeys(_OUTCOMES, 0)
    handed: dict[str, int] = {}
    for outcome, reason, count in rows:
        if outcome == "handed_over":
            handed[reason or "unknown"] = handed.get(reason or "unknown", 0) + count
        else:
            result[outcome] = result.get(outcome, 0) + count
    result["handed_over"] = handed
    return result


def _cost(row: dict[str, Any], configured: bool, attempted: int, rescued: int) -> dict[str, Any]:
    known = configured and row["unpriced"] == 0
    total, on_rescued = row["total"], row["rescued"]

    def money(value: Decimal) -> float | None:
        return float(value) if known else None

    return {
        "currency": "INR",
        "prices_configured": configured,
        "total": money(total),
        "rescued_cost": money(on_rescued),
        "non_rescued_cost": money(total - on_rescued),
        "avg_cost_per_attempt": _ratio(total, attempted) if known else None,
        "effective_cost_per_rescue": _ratio(total, rescued) if known else None,
    }


class MetricsService:
    def __init__(self, db: Database, settings: Settings, clock: Clock) -> None:
        self._db = db
        self._clock = clock
        self._repo = MetricsRepo()
        self._prices_set = (
            settings.price_llm_input_per_mtok is not None
            and settings.price_llm_output_per_mtok is not None
        )
        self._cache: dict[tuple, tuple[float, dict[str, Any]]] = {}

    async def get(
        self, start: datetime, end: datetime, brand: str | None, channel: str | None
    ) -> dict[str, Any]:
        if start >= end:
            raise BadRange("from must be before to")
        key = (start, end, brand, channel)
        cached = self._cache.get(key)
        if cached and self._clock.monotonic() - cached[0] < CACHE_TTL_S:
            return cached[1]
        async with self._db.tx() as tx:
            by_channel = {
                name: await self._figures(tx, start, end, brand, name) for name in CHANNELS
            }
            figures = (
                by_channel[channel]
                if channel in by_channel
                else await self._figures(tx, start, end, brand, channel)
            )
        result = {
            "window": {"from": start.isoformat(), "to": end.isoformat()},
            "brand": brand,
            "channel": channel,
            **figures,
            "by_channel": by_channel,  # SD-31: grader traffic is never silently counted
        }
        if len(self._cache) >= CACHE_SIZE:
            self._cache.clear()
        self._cache[key] = (self._clock.monotonic(), result)
        return result

    async def _figures(
        self, tx: Tx, start: datetime, end: datetime, brand: str | None, channel: str | None
    ) -> dict[str, Any]:
        where = (start, end, brand, channel)
        s = await self._repo.summary(tx, *where)
        attempted, rescued = s["attempted"], s["rescued"]
        within = _ratio(100 * s["new_within_30"], s["new_contacted"])
        return {
            "attempted": attempted,
            "contacted": s["contacted"],
            "replied": s["replied"],
            "resolved": s["resolved"],
            "rescued": rescued,
            "reattempt_success_rate": _ratio(rescued, attempted),
            "by_outcome": _by_outcome(await self._repo.outcomes(tx, *where)),
            "time_to_first_contact": {
                "new_ndrs": {"p50": s["new_p50"], "p90": s["new_p90"], "within_30_min_pct": within},
                "backlog": {"p50": s["backlog_p50"]},
            },
            "time_to_resolve": {
                "p50": s["resolve_p50"],
                "p90": s["resolve_p90"],
                "from_failed_attempt_p50": s["from_attempt_p50"],
            },
            "cost": _cost(await self._repo.costs(tx, *where), self._prices_set, attempted, rescued),
        }


def metrics_router(db: Database, settings: Settings, clock: Clock, require_ops: RequireOps) -> APIRouter:
    service = MetricsService(db, settings, clock)
    router = APIRouter(dependencies=[Depends(require_ops)])

    @router.get("/api/metrics")
    async def metrics(
        start: str | None = Query(None, alias="from", max_length=40),
        end: str | None = Query(None, alias="to", max_length=40),
        brand: str | None = Query(None, max_length=80),
        channel: str | None = Query(None, max_length=20),
    ) -> dict[str, Any]:
        return await service.get(parse_moment(start), parse_moment(end), brand or None, channel or None)

    return router
