"""Every time of a run hangs on one start, so a later run is the same run with moved timestamps.

The start is 09:00 IST on the first Monday on or after the chosen date. "Tomorrow" is then never a
Sunday by chance, and the result does not depend on the day the harness is run.
"""

import re
from datetime import UTC, date, datetime, time, timedelta

from app.core.clock import IST

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_START = "mon 09:00"
_WHEN = re.compile(rf"({'|'.join(DAYS)}) ([01]\d|2[0-3]):([0-5]\d)")
_PLACEHOLDER = re.compile(r"\{([+-]\d+) (date|numeric|day|weekday|month)\}")
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December")  # fmt: skip


def monday_from(day: date) -> date:
    return day + timedelta(days=-day.weekday() % 7)


def at(monday: date, when: str = DEFAULT_START) -> datetime:
    """ "sat 18:30" in the week of the run, as UTC."""
    if (match := _WHEN.fullmatch(when)) is None:
        raise ValueError(f"not a weekday and a time: {when!r}")
    day = monday + timedelta(days=DAYS.index(match[1]))
    return datetime.combine(day, time(int(match[2]), int(match[3])), IST).astimezone(UTC)


def booked_day(day: str, today: date) -> date:
    """ "+2" is two days after the chat starts, "wed" the next Wednesday, today included."""
    if day in DAYS:
        return today + timedelta(days=(DAYS.index(day) - today.weekday()) % 7)
    return today + timedelta(days=int(day))


def fill(text: str, today: date) -> str:
    """``{+2 date}`` is "30 December", ``{+2 numeric}`` "30/12", ``{+2 day}`` "30", ``{+2 weekday}``
    "Wednesday" and ``{+2 month}`` "December", counted from the day the chat starts."""

    def value(match: re.Match[str]) -> str:
        day = today + timedelta(days=int(match[1]))
        return {
            "date": f"{day.day} {_MONTHS[day.month - 1]}",
            "numeric": f"{day.day}/{day.month}",
            "day": str(day.day),
            "weekday": _WEEKDAYS[day.weekday()],
            "month": _MONTHS[day.month - 1],
        }[match[2]]

    return _PLACEHOLDER.sub(value, text)
