"""Row models and other plain data shared between modules (LLD 01 section 1.8).

They live in core, not in app.db, so that the pure decision code can use them without importing I/O.
Encrypted columns are held as Sealed and are only readable through reveal().
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.crypto import Crypto
from app.core.enums import (
    Action,
    ChannelName,
    Flow,
    JobKind,
    Language,
    Mode,
    Outcome,
    ReasonReading,
    State,
    TimelineType,
    WriteStatus,
)

DeliveryState = Literal[
    "queued", "sent", "delivered", "read", "failed", "blocked", "awaiting_pickup", "received"
]
DeliveryStatus = Literal["sent", "delivered", "read", "failed"]
MessageKind = Literal["opener", "reply", "reminder", "stop_confirm", "handover", "human", "inbound"]
Author = Literal["customer", "agent", "human", "system"]
Direction = Literal["in", "out"]

# Which current statuses a delivery update may replace: it only moves forward (LLD 01 section 3.4).
_ADVANCE_FROM: dict[str, tuple[str, ...]] = {
    "sent": ("queued",),
    "delivered": ("queued", "sent", "awaiting_pickup"),
    "read": ("queued", "sent", "awaiting_pickup", "delivered"),
    "failed": ("queued", "sent"),
}


def delivery_sources(status: DeliveryStatus) -> tuple[str, ...]:
    return _ADVANCE_FROM[status]


def can_advance(current: str, status: DeliveryStatus) -> bool:
    return current in _ADVANCE_FROM[status]


class _Row(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class Sealed(_Row):
    """A Crypto.seal() value. Built from the stored bytes."""

    blob: bytes = Field(repr=False)

    @model_validator(mode="before")
    @classmethod
    def _from_bytes(cls, data: Any) -> Any:
        return {"blob": bytes(data)} if isinstance(data, (bytes, bytearray, memoryview)) else data

    def reveal(self, crypto: Crypto) -> str:
        return crypto.open(self.blob)


class StopPlan(BaseModel):
    """LLD 05 section 1.5. Stored in conversation.stop_plan."""

    created_at: datetime
    steps_done: list[Literal["opt_out"]] = []  # STOP never writes an RTO (SD-41)
    awaiting: list[str] = []  # writes still being made at STOP: they go first (SD-46)


class ContactRow(_Row):
    id: str
    tenant_ref: str
    phone_hash: bytes = Field(repr=False)
    phone: Sealed
    name: Sealed
    preferred_language: str | None
    opted_out: bool
    opted_out_at: datetime | None
    created_at: datetime


class ShipmentRow(_Row):
    tenant_ref: str
    awb: str
    last_status: str | None
    status_at: datetime | None


class NewNdr(_Row):
    tenant_ref: str
    ndr_id: str
    awb: str
    brand: str
    reason_code: str
    courier_remark: str | None = Field(default=None, repr=False)
    attempt_no: int
    attempted_at: datetime
    payment_mode: str
    cod_amount: Decimal | None = None
    contact_id: str
    address: Sealed  # sealed json {line1, city, pincode}
    items: list[dict[str, Any]]
    first_contact_deadline: datetime
    is_new: bool
    tms_status: Literal["open", "closed"] = "open"


class NdrRow(NewNdr):
    handled_by_us: bool
    first_seen_at: datetime
    last_seen_open_at: datetime | None
    closed_seen_at: datetime | None


class NewConversation(_Row):
    id: str
    tenant_ref: str
    ndr_id: str
    channel: ChannelName
    flow: Flow
    state: State = State.NEW
    language: Language | None = None
    draft: Sealed | None = None


class ConversationRow(_Row):
    id: str
    tenant_ref: str
    ndr_id: str
    channel: ChannelName
    flow: Flow
    state: State
    mode: Mode
    assigned_to: int | None
    language: Language | None
    version: int
    lease_owner: str | None
    lease_token: int
    lease_until: datetime | None
    draft: Sealed | None
    tries: dict[str, int]
    declined: tuple[str, ...]
    stop_plan: StopPlan | None
    outcome: Outcome | None
    outcome_reason: str | None
    needs_ops: bool
    needs_ops_reason: str | None
    abuse_flag: bool
    understood_reason: ReasonReading | None = None
    reminder_sent_at: datetime | None
    opened_at: datetime | None
    first_contact_at: datetime | None
    last_inbound_at: datetime | None
    last_message_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ConversationRef:
    """What names a conversation to the gateway and the channels (LLD 06 §2, 09 §2). Ids only."""

    conversation_id: str
    tenant_ref: str
    ndr_id: str
    awb: str


class ConversationChanges(BaseModel):
    """A partial update for commit_fenced: only the fields that are set are written.

    mode, assigned_to, first_contact_at and last_inbound_at are not here on purpose.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: State | None = None
    flow: Flow | None = None
    draft: Sealed | None = None
    tries: dict[str, int] | None = None
    declined: tuple[str, ...] | None = None
    stop_plan: StopPlan | None = None
    outcome: Outcome | None = None
    outcome_reason: str | None = None
    needs_ops: bool | None = None
    needs_ops_reason: str | None = None
    abuse_flag: bool | None = None
    understood_reason: ReasonReading | None = None
    language: Language | None = None
    reminder_sent_at: datetime | None = None
    opened_at: datetime | None = None
    last_message_at: datetime | None = None
    resolved_at: datetime | None = None


@dataclass(frozen=True)
class LeaseGrant:
    conversation_id: str
    owner: str
    token: int


class NewInbound(_Row):
    id: str
    conversation_id: str | None
    channel: ChannelName
    external_id: str | None
    text: str | None = Field(default=None, repr=False)
    language: Language | None = None


class NewOutbound(_Row):
    id: str
    conversation_id: str
    channel: ChannelName
    author: Literal["agent", "human", "system"]
    author_user_id: int | None = None
    kind: MessageKind
    text: str = Field(repr=False)
    content: dict[str, Any] = {}
    language: Language | None = None


class MessageRow(_Row):
    id: str
    conversation_id: str | None
    channel: ChannelName
    direction: Direction
    author: Author
    author_user_id: int | None
    kind: MessageKind
    text: str | None = Field(repr=False)
    content: dict[str, Any]
    language: Language | None
    external_id: str | None
    delivery: DeliveryState
    delivery_error: str | None
    block_reason: str | None
    processed_at: datetime | None
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None


class NewWrite(_Row):
    id: str
    conversation_id: str
    tenant_ref: str
    ndr_id: str
    awb: str
    action: Action
    payload: Sealed  # sealed canonical JSON
    payload_hash: str
    idempotency_key: str
    key_ref: Literal["own", "eval"]
    source: Literal["agent", "human"]
    created_by: int | None = None


class WriteRow(NewWrite):
    status: WriteStatus
    reject_code: str | None
    replayed: bool
    attempts: int
    first_attempt_at: datetime | None
    last_attempt_at: datetime | None
    next_retry_at: datetime | None
    retry_round: int
    settled_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class NewJob:
    kind: JobKind
    priority: int
    due_at: datetime
    sort_at: datetime | None = None  # None: same as due_at
    conversation_id: str | None = None
    write_id: str | None = None
    message_id: str | None = None
    dedupe_key: str | None = None
    max_attempts: int = 8


class JobRow(_Row):
    id: int
    kind: JobKind
    conversation_id: str | None
    write_id: str | None
    message_id: str | None
    priority: int
    sort_at: datetime
    due_at: datetime
    status: Literal["queued", "running", "done", "dead"]
    attempts: int
    max_attempts: int
    locked_by: str | None
    locked_until: datetime | None
    dedupe_key: str | None
    last_error: str | None
    created_at: datetime
    finished_at: datetime | None


class PollStateRow(_Row):
    """Everything the poller needs to go on after a restart (LLD 01 §1.11)."""

    tenant_ref: str
    open_total: int | None = None
    sweep_id: int = 0  # 1 is the first load
    next_page: int | None = None  # None: no sweep runs; 0: all pages read
    first_page: int | None = None
    sweep_started_at: datetime | None = None
    sweep_closed_total: int | None = None
    sweep_doubt: bool = False
    sweep_lookups: int = 0
    closed_total_base: int = 0
    last_sweep_started_at: datetime | None = None
    last_sweep_ended_at: datetime | None = None
    load_completed_at: datetime | None = None
    last_tail_at: datetime | None = None
    catchup_since: datetime | None = None
    closed_marker: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class TimelineSpec:
    """A timeline entry that decide() asks for. The Recorder validates the details when it writes."""

    type: TimelineType
    details: dict[str, Any] | None = None
