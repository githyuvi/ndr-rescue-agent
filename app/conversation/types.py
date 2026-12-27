"""What the engine reads, what a customer turn means, and what it decides (LLD 05 §1). Plain data."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import (
    Action,
    AlertKind,
    Language,
    Outcome,
    ReasonCode,
    Slot,
    State,
    WriteStatus,
)
from app.core.records import (
    ConversationChanges,
    ConversationRow,
    MessageRow,
    NewJob,
    TimelineSpec,
    WriteRow,
)
from app.core.replies import ReplySpec
from app.core.writes import WriteResult
from app.domain.address import AddressDraft, AddressParse, AddressProposal
from app.domain.brands import BrandConfig
from app.domain.dates import DayExpr
from app.domain.pincode import PincodeResult
from app.understanding.rules import RuleResult
from app.understanding.schema import RefusalReason, Understanding

# ------------------------------------------------------------------------------------------- context


class Question(StrEnum):
    DAY = "day"
    SLOT = "slot"
    ADDRESS = "address"
    PINCODE = "pincode"
    ACCEPTANCE = "acceptance"
    REASON = "reason"
    OPTIONS = "options"
    CONFIRM = "confirm"
    # Only in the general flow (SD-59, SD-62):
    ORDER = "order"  # is this your order, and are the details correct?
    WHAT_WRONG = "what_wrong"  # which detail is not correct?
    WHOSE = "whose"  # is this a wrong number, or an order you never placed?


MAX_TRIES = 3  # SD-22
OFF_TOPIC = "off_topic"  # the key in ``tries`` that counts off-topic messages in a row (SD-61)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class ReattemptProposal(_Model):
    kind: Literal["reattempt"] = "reattempt"
    date: date
    slot: Slot


class PrepaidProposal(_Model):
    kind: Literal["prepaid"] = "prepaid"


class CancelProposal(_Model):
    kind: Literal["cancel"] = "cancel"
    cause: Literal["not_ordered", "customer_cancel"]


Proposal = Annotated[
    ReattemptProposal | AddressProposal | PrepaidProposal | CancelProposal, Field(discriminator="kind")
]


class Draft(_Model):
    """Stored encrypted in conversation.draft_enc: it can hold an address."""

    question: Question | None = None
    day: DayExpr | None = None
    slot: Slot | None = None
    address: AddressDraft = AddressDraft()
    proposal: Proposal | None = None
    refusal_hint: Literal["not_ordered", "refused_at_door"] | None = None
    by_other: bool = False  # somebody else than the customer is writing (SD-66)
    deceased: bool = False  # the customer has died (SD-67)
    wants_prepaid: bool = False  # asked for together with a day, offered once that is booked (SD-70)
    asked_language: Language | None = None  # SD-71


@dataclass(frozen=True)
class NdrFacts:
    tenant_ref: str
    ndr_id: str
    awb: str
    brand: str
    reason_code: ReasonCode | None  # None: nobody could tell what the TMS value means (SD-58)
    courier_remark: str | None = field(repr=False, default=None)
    payment_mode: str = "COD"
    city: str = field(repr=False, default="")
    item: str = "order"
    # What the general opener shows (SD-59)
    items: tuple[tuple[str, int], ...] = ()  # (name, quantity)
    address_hint: str = field(repr=False, default="")  # without the house or flat number
    cod_amount: Decimal | None = None
    closed_in_tms: bool = False


@dataclass(frozen=True)
class ContactFacts:
    id: str
    opted_out: bool
    preferred_language: str | None = None


_FIXES = (Action.REATTEMPT, Action.ADDRESS, Action.PAYMENT_MODE)


@dataclass(frozen=True)
class WritesSummary:
    by_action: Mapping[Action, WriteRow] = field(default_factory=dict)  # latest row per action

    def applied(self, action: Action) -> bool:
        row = self.by_action.get(action)
        return row is not None and row.status in (WriteStatus.CONFIRMED, WriteStatus.RECONCILED)

    def active(self, action: Action) -> bool:
        row = self.by_action.get(action)
        return row is not None and row.status in (WriteStatus.PENDING, WriteStatus.SENT)

    def any_active(self) -> bool:
        return any(self.active(action) for action in Action)

    def any_fix_applied(self) -> bool:
        return any(self.applied(action) for action in _FIXES)


@dataclass(frozen=True)
class TurnContext:
    conv: ConversationRow
    ndr: NdrFacts
    contact: ContactFacts
    brand: BrandConfig
    draft: Draft
    writes: WritesSummary
    now: datetime
    superseded: bool = False  # closed, and another conversation is active for the same NDR


# --------------------------------------------------------------------------------------- observation


@dataclass(frozen=True)
class Observation:
    now: datetime
    language: Language
    rule: RuleResult | None = None  # None for a message without text
    understanding: Understanding | None = None
    gateway_failed: bool = False
    address: AddressParse | None = None
    pincode: PincodeResult | None = None
    non_text: bool = False
    # Read by code from the customer's own text, to check what the model made of it.
    yes_word: bool = True  # a word that says yes is in the message
    holds_address: bool = False  # the masker hid an address in it


# ------------------------------------------------------------------------------------------- signals
# What the customer said, after interrupt precedence (LLD 05 §3.7.1).


@dataclass(frozen=True)
class Sig:
    pass


class Stop(Sig):
    pass


class Abuse(Sig):
    pass


class CallbackRequest(Sig):
    pass


@dataclass(frozen=True)
class Cancel(Sig):
    not_ordered: bool = False


class Discount(Sig):
    pass


class ChangeBooking(Sig):
    pass


class OffTopic(Sig):
    pass


class NonText(Sig):
    pass


class WrongNumber(Sig):
    pass


class AskWhy(Sig):
    pass


class OtherRequest(Sig):
    pass


class Bereaved(Sig):
    """The customer has died (SD-67)."""


class AlreadyReceived(Sig):
    pass


class LanguageRequest(Sig):
    pass


class Redeliver(Sig):
    """Wants the delivery, but named no day or slot yet."""


class Unclear(Sig):
    pass


class Yes(Sig):
    pass


class No(Sig):
    pass


@dataclass(frozen=True)
class Schedule(Sig):
    day: DayExpr | None = None
    slot: Slot | None = None


class AddressGiven(Sig):
    pass


class AddressOk(Sig):
    pass


class PrepaidAccept(Sig):
    pass


class PrepaidDecline(Sig):
    pass


@dataclass(frozen=True)
class Reason(Sig):
    reason: RefusalReason = RefusalReason.OTHER


# ------------------------------------------------------------------------------------------ decision


@dataclass(frozen=True)
class WriteRequest:
    action: Action
    payload: Mapping[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Decision:
    """``changes`` never holds the draft: the caller seals ``draft`` and adds it."""

    changes: ConversationChanges = field(default_factory=ConversationChanges)
    draft: Draft | None = field(default=None, repr=False)
    replies: tuple[ReplySpec, ...] = ()
    writes: tuple[WriteRequest, ...] = ()
    timeline: tuple[TimelineSpec, ...] = ()
    jobs: tuple[NewJob, ...] = ()
    suppress_contact: bool = False
    alerts: tuple[AlertKind, ...] = ()


@dataclass(frozen=True)
class SettledWrite:
    action: Action
    result: WriteResult
    source: Literal["agent", "human"] = "agent"
    payload: Mapping[str, Any] = field(default_factory=dict, repr=False)


# ------------------------------------------------------------------------------------------- results


@dataclass(frozen=True)
class WriteStatusView:
    write_id: str
    action: Action
    status: WriteStatus
    reject_code: str | None = None


@dataclass(frozen=True)
class TurnResult:
    state_after: State
    outcome: Outcome | None = None
    outbound: tuple[MessageRow, ...] = ()  # in send order
    writes: tuple[WriteStatusView, ...] = ()
