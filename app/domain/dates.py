"""Date and slot resolution in IST (LLD 07 §3.1). Pure."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.clock import IST
from app.core.enums import Slot


class Weekday(StrEnum):
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"
    SUN = "sun"


_WEEKDAYS = tuple(Weekday)  # index matches date.weekday()


# DayExpr: what the customer said, before code turns it into a date (LLD 06 §1.4).
class _Expr(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RelativeDay(_Expr):
    kind: Literal["relative"] = "relative"
    offset_days: int


class WeekdayDay(_Expr):
    kind: Literal["weekday"] = "weekday"
    weekday: Weekday


class CalendarDay(_Expr):
    kind: Literal["calendar"] = "calendar"
    day: int
    month: int


DayExpr = Annotated[RelativeDay | WeekdayDay | CalendarDay, Field(discriminator="kind")]

RejectReason = Literal["past", "beyond_window", "sunday", "slot_passed", "ambiguous"]


@dataclass(frozen=True)
class Resolved:
    date: date
    slot: Slot | None


@dataclass(frozen=True)
class Rejected:
    reason: RejectReason
    options: tuple[date, ...]  # valid dates to offer in the reply


DateResult = Resolved | Rejected

WINDOW_DAYS = 3  # today ... today + 3, IST
SLOT_CUTOFF_IST: dict[Slot, time | None] = {  # assumption H4+
    Slot.MORNING: time(12, 0),
    Slot.AFTERNOON: time(16, 0),
    Slot.EVENING: None,
}
REATTEMPT_NOTE = "Customer confirmed via NDR Rescue chat"  # fixed text: keeps the idempotency key stable
RTO_REASON = {
    "not_ordered": "Customer says not ordered; confirmed cancellation",
    "customer_cancel": "Customer confirmed cancellation",
    "customer_opted_out": "Customer sent STOP after a fix (SD-08, SD-21)",
}

_SUNDAY = 6
_YEAR_ROLLOVER_GRACE = timedelta(days=7)


def _slot_passed(slot: Slot, now_ist: datetime) -> bool:
    cutoff = SLOT_CUTOFF_IST[slot]
    return cutoff is not None and now_ist.time() >= cutoff


def valid_dates(now: datetime) -> tuple[date, ...]:
    """Today to today + 3 without Sunday; today only while some slot is still open."""
    local = now.astimezone(IST)
    today = local.date()
    open_today = any(not _slot_passed(slot, local) for slot in Slot)
    days = (today + timedelta(days=offset) for offset in range(WINDOW_DAYS + 1))
    return tuple(d for d in days if d.weekday() != _SUNDAY and (d != today or open_today))


def validate_concrete(d: date, slot: Slot | None, now: datetime) -> DateResult:
    """Check a concrete date: desk writes, and a "yes" that arrives late."""
    local = now.astimezone(IST)
    today = local.date()
    reason: RejectReason | None = None
    if d < today:
        reason = "past"
    elif d > today + timedelta(days=WINDOW_DAYS):
        reason = "beyond_window"
    elif d.weekday() == _SUNDAY:
        reason = "sunday"
    elif slot and d == today and _slot_passed(slot, local):
        reason = "slot_passed"
    return Rejected(reason, valid_dates(now)) if reason else Resolved(d, slot)


def resolve_day(expr: DayExpr, slot: Slot | None, now: datetime) -> DateResult:
    today = now.astimezone(IST).date()
    try:
        match expr:
            case RelativeDay(offset_days=offset):
                d = today + timedelta(days=offset)
            case WeekdayDay(weekday=weekday):
                d = today + timedelta(days=(_WEEKDAYS.index(weekday) - today.weekday()) % 7)
            case CalendarDay(day=day, month=month):
                d = date(today.year, month, day)
                if d < today and today - d > _YEAR_ROLLOVER_GRACE:  # "2 Jan" said on 30 Dec
                    d = date(today.year + 1, month, day)
    except (ValueError, OverflowError):  # "31 Feb", or an offset outside the calendar
        return Rejected("ambiguous", valid_dates(now))
    return validate_concrete(d, slot, now)
