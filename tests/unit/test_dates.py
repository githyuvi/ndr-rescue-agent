from datetime import date, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.clock import IST
from app.core.enums import Slot
from app.domain.dates import (
    CalendarDay,
    DayExpr,
    Rejected,
    RelativeDay,
    Resolved,
    Weekday,
    WeekdayDay,
    resolve_day,
    valid_dates,
    validate_concrete,
)

START = datetime(2026, 12, 20, tzinfo=IST)
HOURS = [START + timedelta(hours=h) for h in range(21 * 24)]  # three weeks across the year end


def ist(*args: int) -> datetime:
    return datetime(*args, tzinfo=IST)


def exprs() -> list[DayExpr]:
    return (
        [RelativeDay(offset_days=k) for k in range(-7, 15)]
        + [WeekdayDay(weekday=w) for w in Weekday]
        + [CalendarDay(day=d, month=m) for d, m in [(20, 12), (28, 12), (31, 12), (1, 1), (2, 1), (31, 2)]]
    )


def test_resolved_is_never_a_sunday_past_or_beyond_the_window():
    for now in HOURS:
        today = now.date()
        for expr in exprs():
            for slot in (None, *Slot):
                result = resolve_day(expr, slot, now)
                if isinstance(result, Resolved):
                    assert today <= result.date <= today + timedelta(days=3)
                    assert result.date.weekday() != 6
                    if result.date == today and slot is Slot.MORNING:
                        assert now.hour < 12
                    if result.date == today and slot is Slot.AFTERNOON:
                        assert now.hour < 16
                else:
                    assert result.options == valid_dates(now)


def test_options_are_never_empty_and_always_valid():
    for now in HOURS:
        options = valid_dates(now)
        assert options
        assert all(isinstance(validate_concrete(d, None, now), Resolved) for d in options)


@given(
    st.datetimes(min_value=datetime(2026, 1, 1), max_value=datetime(2028, 12, 1)),
    st.integers(min_value=-7, max_value=14),
)
def test_relative_day_property(naive, offset):
    now = naive.replace(tzinfo=IST)
    result = resolve_day(RelativeDay(offset_days=offset), None, now)
    target = now.date() + timedelta(days=offset)
    if 0 <= offset <= 3 and target.weekday() != 6:
        assert result == Resolved(target, None)
    else:
        assert isinstance(result, Rejected)


def test_parso_from_thursday_and_friday():
    parso = RelativeDay(offset_days=2)
    assert resolve_day(parso, None, ist(2026, 12, 24, 10)) == Resolved(date(2026, 12, 26), None)
    assert resolve_day(parso, None, ist(2026, 12, 25, 10)) == Rejected(
        "sunday", (date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 28))
    )


def test_weekday_name_includes_today():
    result = resolve_day(WeekdayDay(weekday=Weekday.FRI), None, ist(2026, 12, 25, 10))
    assert result == Resolved(date(2026, 12, 25), None)


def test_kal_uses_the_ist_date_not_the_utc_date():
    from datetime import UTC

    now = datetime(2026, 12, 23, 19, 0, tzinfo=UTC)  # 00:30 IST on the 24th
    assert resolve_day(RelativeDay(offset_days=1), None, now) == Resolved(date(2026, 12, 25), None)
    late = ist(2026, 12, 24, 23, 30)
    assert resolve_day(RelativeDay(offset_days=1), None, late) == Resolved(date(2026, 12, 25), None)


def test_calendar_day_rolls_into_the_next_year():
    assert resolve_day(CalendarDay(day=2, month=1), None, ist(2026, 12, 30, 10)) == Resolved(
        date(2027, 1, 2), None
    )
    past = resolve_day(CalendarDay(day=20, month=12), None, ist(2026, 12, 24, 10))
    assert isinstance(past, Rejected) and past.reason == "past"


@pytest.mark.parametrize("day,month", [(31, 2), (0, 1), (1, 13)])
def test_impossible_calendar_day_is_ambiguous(day, month):
    result = resolve_day(CalendarDay(day=day, month=month), None, ist(2026, 12, 24, 10))
    assert isinstance(result, Rejected) and result.reason == "ambiguous"


@pytest.mark.parametrize(
    "hour,minute,slot,ok",
    [
        (11, 59, Slot.MORNING, True),
        (12, 5, Slot.MORNING, False),
        (15, 59, Slot.AFTERNOON, True),
        (16, 0, Slot.AFTERNOON, False),
        (22, 0, Slot.EVENING, True),
    ],
)
def test_today_slot_cutoffs(hour, minute, slot, ok):
    now = ist(2026, 12, 24, hour, minute)
    result = resolve_day(RelativeDay(offset_days=0), slot, now)
    if ok:
        assert result == Resolved(now.date(), slot)
    else:
        assert isinstance(result, Rejected) and result.reason == "slot_passed"
