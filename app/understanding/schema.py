"""The gateway contract and the wire schema sent to the model (HLD §4.8, LLD 06 §1.4, §1.5 and §3.7).

The LLM output is data, never a command (I7): the schema has no free-text field, and everything the
model returns is validated here before any code acts on it.
"""

from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, InstanceOf, StrictFloat, StrictInt, model_validator

from app.core.enums import Language, Slot
from app.domain.dates import CalendarDay, DayExpr, RelativeDay, Weekday, WeekdayDay
from app.understanding.masker import MaskedText

MAX_RECENT_TURNS = 4
# Offsets outside 0..3 are passed on, so that resolve_day can answer "past" or "beyond the window".
MIN_OFFSET_DAYS, MAX_OFFSET_DAYS = -7, 14


class Intent(StrEnum):
    SCHEDULE = "schedule"
    CONFIRM_YES = "confirm_yes"
    CONFIRM_NO = "confirm_no"
    ACCEPT_PREPAID = "accept_prepaid"
    DECLINE_PREPAID = "decline_prepaid"
    GIVE_REASON = "give_reason"
    CANCEL_ORDER = "cancel_order"
    NOT_ORDERED = "not_ordered"
    DISCOUNT_OR_REFUND = "discount_or_refund"
    CHANGE_BOOKING = "change_booking"
    CALLBACK_REQUEST = "callback_request"  # SD-34: "call me instead". Goes to the desk, not an opt-out.
    OFF_TOPIC = "off_topic"
    ABUSE = "abuse"
    STOP = "stop"
    UNCLEAR = "unclear"


class RefusalReason(StrEnum):
    NOT_ORDERED = "not_ordered"
    NOT_HOME = "not_home"
    ADDRESS_WRONG = "address_wrong"
    NO_CASH = "no_cash"
    CHANGED_MIND = "changed_mind"
    OTHER = "other"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


# --------------------------------------------------------------------------------------------- input


class UnderstandInput(_Frozen):
    """What goes to the model. Text can only be MaskedText (I2)."""

    message: InstanceOf[MaskedText]
    recent_turns: tuple[tuple[Literal["customer", "agent"], InstanceOf[MaskedText]], ...] = Field(
        default=(), max_length=MAX_RECENT_TURNS
    )
    flow: Literal["reschedule", "prepaid", "refusal", "cancel", "generic"]
    state: Literal["OPENED", "REMINDED", "COLLECTING", "CONFIRMING", "CLOSED"]
    expecting: tuple[Literal["day", "slot", "acceptance", "reason", "yes_no"], ...] = ()
    language_hint: Language | None = None


# -------------------------------------------------------------------------------------------- output


class Schedule(_Frozen):
    day: DayExpr | None = None
    slot: Slot | None = None
    clock_time: str | None = None  # "HH:MM"; code maps it to a slot


class _Wire(_Frozen):
    """The flat object the model returns. Every key is required, as in WIRE_SCHEMA."""

    language: Language
    intent: Intent
    day_kind: Literal["relative", "weekday", "calendar", "none"]
    offset_days: StrictInt | None
    weekday: Weekday | None
    cal_day: StrictInt | None
    cal_month: StrictInt | None
    slot: Slot | None
    clock_time: str | None = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    refusal_reason: RefusalReason | None
    confidence: StrictFloat = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        needed = {
            "relative": {"offset_days"},
            "weekday": {"weekday"},
            "calendar": {"cal_day", "cal_month"},
            "none": set(),
        }[self.day_kind]
        day_fields = ("offset_days", "weekday", "cal_day", "cal_month")
        given = {name for name in day_fields if getattr(self, name) is not None}
        if given != needed:
            raise ValueError("day fields do not match day_kind")
        if self.offset_days is not None and not MIN_OFFSET_DAYS <= self.offset_days <= MAX_OFFSET_DAYS:
            raise ValueError("offset_days out of range")
        if self.cal_day is not None and not (1 <= self.cal_day <= 31 and 1 <= self.cal_month <= 12):
            raise ValueError("calendar date out of range")
        if self.intent is Intent.GIVE_REASON and self.refusal_reason is None:
            raise ValueError("give_reason needs a refusal_reason")
        return self


class Understanding(_Frozen):
    language: Language
    intent: Intent
    schedule: Schedule | None = None
    refusal_reason: RefusalReason | None = None
    confidence: float = Field(ge=0, le=1)

    @classmethod
    def from_wire(cls, data: Any) -> Self:
        """Raises ValueError (pydantic's ValidationError is one) on anything that does not fit."""
        wire = _Wire.model_validate(data)
        day: DayExpr | None = None
        if wire.day_kind == "relative":
            day = RelativeDay(offset_days=wire.offset_days)
        elif wire.day_kind == "weekday":
            day = WeekdayDay(weekday=wire.weekday)
        elif wire.day_kind == "calendar":
            day = CalendarDay(day=wire.cal_day, month=wire.cal_month)
        schedule = None
        if day or wire.slot or wire.clock_time:
            schedule = Schedule(day=day, slot=wire.slot, clock_time=wire.clock_time)
        return cls(
            language=wire.language,
            intent=wire.intent,
            schedule=schedule,
            refusal_reason=wire.refusal_reason,
            confidence=wire.confidence,
        )


class GatewayError(_Frozen):
    kind: Literal["timeout", "transient", "invalid_output", "refused", "misconfigured", "deadline"]


# ---------------------------------------------------------------------------------------- wire schema


def _nullable(kind: str, values: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": [kind, "null"]}
    if values is not None:
        schema["enum"] = [*values, None]
    return schema


def _build_wire_schema() -> dict[str, Any]:
    properties: dict[str, Any] = {
        "language": {"type": "string", "enum": [v.value for v in Language]},
        "intent": {"type": "string", "enum": [v.value for v in Intent]},
        "day_kind": {"type": "string", "enum": ["relative", "weekday", "calendar", "none"]},
        "offset_days": _nullable("integer"),
        "weekday": _nullable("string", [v.value for v in Weekday]),
        "cal_day": _nullable("integer"),
        "cal_month": _nullable("integer"),
        "slot": _nullable("string", [v.value for v in Slot]),
        "clock_time": _nullable("string"),
        "refusal_reason": _nullable("string", [v.value for v in RefusalReason]),
        "confidence": {"type": "number"},
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


WIRE_SCHEMA: dict[str, Any] = _build_wire_schema()
