"""The gateway contract and the wire schemas sent to the model (LLD 06 §1.4, §1.5 and §3.7).

The LLM output is data, never a command (I7): the schema has no free-text field, and everything the
model returns is validated here before any code acts on it.
"""

from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, InstanceOf, StrictFloat, StrictInt, model_validator

from app.core.enums import Language, ReasonReading, Slot
from app.domain.dates import CalendarDay, DayExpr, RelativeDay, Weekday, WeekdayDay
from app.understanding.masker import MaskedText

MAX_RECENT_TURNS = 4
# Offsets outside 0..3 are passed on, so that resolve_day can answer "past" or "beyond the window".
MIN_OFFSET_DAYS, MAX_OFFSET_DAYS = -7, 14
# A wrong reading tells the customer something false; UNKNOWN only asks one more question (SD-59).
MIN_REASON_CONFIDENCE = 0.6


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
    WRONG_NUMBER = "wrong_number"  # SD-62: we reached somebody else
    ASK_WHY = "ask_why"  # SD-62: "why was it not delivered?"
    OTHER_REQUEST = "other_request"  # SD-60: about this delivery, and nothing the agent can do
    BEREAVEMENT = "bereavement"  # SD-67: the customer has died
    ALREADY_RECEIVED = "already_received"  # SD-73: the parcel has come
    LANGUAGE_REQUEST = "language_request"  # SD-71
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


class Also(StrEnum):
    """A second wish in the same message."""

    PREPAID = "prepaid"  # SD-70: a delivery day, and to pay online
    NEW_ADDRESS = "new_address"  # SD-70: a delivery day, and another address
    OTHER_PARCEL = "other_parcel"  # SD-75: the same day for another parcel too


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
    expecting: tuple[Literal["day", "slot", "acceptance", "reason", "yes_no", "whose_order"], ...] = ()
    language_hint: Language | None = None


class ReasonInput(_Frozen):
    """An unfamiliar reason code and the courier remark, for ``LlmGateway.read_reason`` (SD-58)."""

    code: InstanceOf[MaskedText]
    remark: InstanceOf[MaskedText] | None = None


# -------------------------------------------------------------------------------------------- output


class Schedule(_Frozen):
    day: DayExpr | None = None
    slot: Slot | None = None
    clock_time: str | None = None  # "HH:MM"; code maps it to a slot


class _Wire(_Frozen):
    """The flat object the model returns. WIRE_SCHEMA requires every key; the last three have a default,
    for a model without a schema mode that leaves one out."""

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
    speaker: Literal["customer", "other"] = "customer"  # SD-66
    also: Also | None = None
    wanted_language: Language | None = None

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
    by_other: bool = False  # the writer says they are not the customer
    also: Also | None = None
    wanted_language: Language | None = None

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
            by_other=wire.speaker == "other",
            also=wire.also,
            wanted_language=wire.wanted_language,
        )


class ReasonAnswer(_Frozen):
    """What an unfamiliar reason means. It is also the flat object the model returns."""

    reading: ReasonReading
    confidence: StrictFloat = Field(ge=0, le=1)

    @classmethod
    def from_wire(cls, data: Any) -> Self:
        """Raises ValueError on anything that does not fit. A guess is read as UNKNOWN."""
        answer = cls.model_validate(data)
        if answer.confidence < MIN_REASON_CONFIDENCE:
            return answer.model_copy(update={"reading": ReasonReading.UNKNOWN})
        return answer


class GatewayError(_Frozen):
    kind: Literal["timeout", "transient", "invalid_output", "refused", "misconfigured", "deadline"]


# --------------------------------------------------------------------------------------- wire schemas


def _nullable(kind: str, values: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": [kind, "null"]}
    if values is not None:
        schema["enum"] = [*values, None]
    return schema


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(properties),
        "properties": properties,
    }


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
        "speaker": {"type": "string", "enum": ["customer", "other"]},
        "also": _nullable("string", [v.value for v in Also]),
        "wanted_language": _nullable("string", [v.value for v in Language]),
    }
    return _object(properties)


WIRE_SCHEMA: dict[str, Any] = _build_wire_schema()
REASON_WIRE_SCHEMA: dict[str, Any] = _object(
    {
        "reading": {"type": "string", "enum": [v.value for v in ReasonReading]},
        "confidence": {"type": "number"},
    }
)
