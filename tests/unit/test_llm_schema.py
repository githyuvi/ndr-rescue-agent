"""The gateway contract: the input types (I2) and every output validation rule (LLD 06 §3.7)."""

import pytest
from pydantic import ValidationError

from app.core.enums import Language, ReasonReading, Slot, State
from app.domain.dates import CalendarDay, RelativeDay, Weekday, WeekdayDay
from app.understanding.masker import KnownPII, Masker
from app.understanding.schema import (
    REASON_WIRE_SCHEMA,
    WIRE_SCHEMA,
    Intent,
    ReasonAnswer,
    ReasonInput,
    RefusalReason,
    Schedule,
    Understanding,
    UnderstandInput,
)

KNOWN = KnownPII(("Asha",), "9876500001", "12 MG Road", "Pune", "411001")


def masked(text: str = "kal aana"):
    return Masker().mask(text, KNOWN)[0]


def wire(**changes) -> dict:
    base = {
        "language": "en", "intent": "schedule", "day_kind": "none", "offset_days": None, "weekday": None,
        "cal_day": None, "cal_month": None, "slot": None, "clock_time": None, "refusal_reason": None,
        "confidence": 0.9, "speaker": "customer", "also": None, "wanted_language": None,
    }  # fmt: skip
    return base | changes


# ----- input -----


def test_input_accepts_masked_text_and_state_values():
    inp = UnderstandInput(
        message=masked(), recent_turns=(("agent", masked("ok")),), flow="reschedule", state=State.CONFIRMING,
        expecting=("whose_order",),
    )  # fmt: skip
    assert str(inp.message) == "kal aana"


@pytest.mark.parametrize(
    "changes",
    [
        {"message": "raw text 9876500001"},
        {"message": None},
        {"recent_turns": (("customer", "raw"),)},
        {"recent_turns": (("customer", masked()),) * 5},
        {"flow": "address"},  # address text never reaches the LLM
        {"state": "WRITING"},
    ],
)
def test_input_refuses(changes):
    values = {"message": masked(), "flow": "generic", "state": "OPENED"} | changes
    with pytest.raises(ValidationError) as caught:
        UnderstandInput(**values)
    assert "9876500001" not in str(caught.value)


def test_reason_input_takes_only_masked_text():
    assert ReasonInput(code=masked("OTHER")).remark is None
    for values in ({"code": "9876500001"}, {"code": masked(), "remark": "9876500001"}, {}):
        with pytest.raises(ValidationError) as caught:
            ReasonInput(**values)
        assert "9876500001" not in str(caught.value)


# ----- output -----


@pytest.mark.parametrize(
    ("changes", "day"),
    [
        ({"day_kind": "relative", "offset_days": 1}, RelativeDay(offset_days=1)),
        ({"day_kind": "relative", "offset_days": -7}, RelativeDay(offset_days=-7)),
        ({"day_kind": "relative", "offset_days": 14}, RelativeDay(offset_days=14)),
        ({"day_kind": "weekday", "weekday": "fri"}, WeekdayDay(weekday=Weekday.FRI)),
        ({"day_kind": "calendar", "cal_day": 31, "cal_month": 12}, CalendarDay(day=31, month=12)),
    ],
)
def test_day_expressions(changes, day):
    assert Understanding.from_wire(wire(**changes)).schedule == Schedule(day=day)


def test_schedule_is_none_without_day_slot_or_time():
    assert Understanding.from_wire(wire()).schedule is None


def test_all_fields():
    u = Understanding.from_wire(
        wire(language="ta", intent="give_reason", refusal_reason="no_cash", slot="evening",
             clock_time="23:59", confidence=1)  # fmt: skip
    )
    assert (u.language, u.intent) == (Language.TA, Intent.GIVE_REASON)
    assert u.refusal_reason == RefusalReason.NO_CASH
    assert u.schedule == Schedule(slot=Slot.EVENING, clock_time="23:59")


@pytest.mark.parametrize("intent", [i.value for i in Intent if i is not Intent.GIVE_REASON])
def test_every_intent_is_accepted(intent):
    assert Understanding.from_wire(wire(intent=intent)).intent == intent


@pytest.mark.parametrize(
    "changes",
    [
        {"language": "fr"},
        {"intent": "book_it_now"},
        {"day_kind": "someday"},
        {"slot": "night"},
        {"weekday": "friday", "day_kind": "weekday"},
        {"refusal_reason": "rain"},
        {"confidence": 1.01},
        {"confidence": -0.1},
        {"confidence": "0.9"},
        {"day_kind": "relative"},
        {"day_kind": "relative", "offset_days": -8},
        {"day_kind": "relative", "offset_days": 15},
        {"day_kind": "relative", "offset_days": "1"},
        {"day_kind": "relative", "offset_days": True},
        {"day_kind": "relative", "offset_days": 1.5},
        {"day_kind": "relative", "offset_days": 1, "weekday": "fri"},
        {"day_kind": "weekday"},
        {"day_kind": "calendar", "cal_day": 5},
        {"day_kind": "calendar", "cal_month": 5},
        {"day_kind": "calendar", "cal_day": 0, "cal_month": 1},
        {"day_kind": "calendar", "cal_day": 32, "cal_month": 1},
        {"day_kind": "calendar", "cal_day": 1, "cal_month": 13},
        {"offset_days": 1},
        {"cal_day": 1},
        {"clock_time": "24:00"},
        {"clock_time": "5:00"},
        {"clock_time": "17:60"},
        {"intent": "give_reason"},
        {"reply": "Your refund is on its way"},  # no free text gets through (I7)
    ],
)
def test_invalid_output_is_refused(changes):
    with pytest.raises(ValueError):
        Understanding.from_wire(wire(**changes))


def test_missing_key_and_non_object_are_refused():
    partial = wire()
    del partial["slot"]
    for bad in (partial, [], "text", None):
        with pytest.raises(ValueError):
            Understanding.from_wire(bad)


@pytest.mark.parametrize("value", [r.value for r in ReasonReading])
def test_every_reading_is_accepted(value):
    assert ReasonAnswer.from_wire({"reading": value, "confidence": 1}).reading == value


@pytest.mark.parametrize(
    "data",
    [
        {"reading": "LOST", "confidence": 0.9},
        {"reading": None, "confidence": 0.9},
        {"reading": "UNKNOWN"},
        {"confidence": 0.9},
        {"reading": "UNKNOWN", "confidence": "0.9"},
        {"reading": "UNKNOWN", "confidence": 1.01},
        {"reading": "UNKNOWN", "confidence": -0.1},
        {"reading": "UNKNOWN", "confidence": 0.9, "why": "free text"},  # I7
        [],
        "UNKNOWN",
        None,
    ],
)
def test_an_invalid_reading_is_refused(data):
    with pytest.raises(ValueError):
        ReasonAnswer.from_wire(data)


def test_who_writes_and_a_second_wish_are_read():
    u = Understanding.from_wire(wire(speaker="other", also="prepaid", wanted_language="ta"))
    assert (u.by_other, u.also, u.wanted_language) == (True, "prepaid", "ta")
    assert Understanding.from_wire(wire()).by_other is False


def test_wire_schema_matches_the_validator():
    assert WIRE_SCHEMA["required"] == list(wire())
    assert WIRE_SCHEMA["additionalProperties"] is False
    assert WIRE_SCHEMA["properties"]["intent"]["enum"] == [i.value for i in Intent]
    assert REASON_WIRE_SCHEMA["required"] == list(ReasonAnswer.model_fields)
    assert REASON_WIRE_SCHEMA["additionalProperties"] is False
    assert REASON_WIRE_SCHEMA["properties"]["reading"]["enum"] == [r.value for r in ReasonReading]
