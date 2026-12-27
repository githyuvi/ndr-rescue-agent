"""Shared enums, stored as text with CHECK constraints (LLD README section 2)."""

from enum import IntEnum, StrEnum
from typing import NewType

# "webchat" and "eval" today; later perhaps others (LLD 09).
ChannelName = NewType("ChannelName", str)


class ReasonCode(StrEnum):
    # Upper case: these are the TMS values (PROJECT_REQUIREMENTS.md), see DEV-015.
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    COD_NOT_READY = "COD_NOT_READY"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"


class ReasonReading(StrEnum):
    """What an unfamiliar reason code and its courier remark mean (SD-58)."""

    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"
    FUTURE_DELIVERY_REQUESTED = "FUTURE_DELIVERY_REQUESTED"
    ADDRESS_ISSUE = "ADDRESS_ISSUE"
    COD_NOT_READY = "COD_NOT_READY"
    CUSTOMER_REFUSED = "CUSTOMER_REFUSED"
    NOT_FIXABLE = "NOT_FIXABLE"  # understood, but the customer cannot fix it, e.g. a lost parcel (SD-60)
    UNKNOWN = "UNKNOWN"  # nothing understood: the customer is asked (SD-59)

    @property
    def reason(self) -> ReasonCode | None:
        return ReasonCode(self.value) if self.value in ReasonCode else None


class Language(StrEnum):
    EN = "en"
    HINGLISH = "hinglish"
    HI = "hi"
    TA = "ta"


class Script(StrEnum):
    LATIN = "latin"
    DEVANAGARI = "devanagari"
    TAMIL = "tamil"
    MIXED = "mixed"
    NONE = "none"


class State(StrEnum):
    # Upper case, matching the CHECK constraint in LLD 01 section 1.3.
    NEW = "NEW"
    OPENED = "OPENED"
    REMINDED = "REMINDED"
    COLLECTING = "COLLECTING"
    CONFIRMING = "CONFIRMING"
    WRITING = "WRITING"
    HANDED_OVER = "HANDED_OVER"
    STOPPING = "STOPPING"
    CLOSED = "CLOSED"


class Mode(StrEnum):
    AGENT = "agent"
    HUMAN = "human"


class Flow(StrEnum):
    RESCHEDULE = "reschedule"
    ADDRESS = "address"
    PREPAID = "prepaid"
    REFUSAL = "refusal"
    CANCEL = "cancel"
    GENERAL = "general"  # the reason is unknown (SD-59)


class Outcome(StrEnum):
    RESCUED_REATTEMPT = "rescued_reattempt"
    RESCUED_ADDRESS = "rescued_address"
    RESCUED_PREPAID = "rescued_prepaid"
    RTO = "rto"
    OPTED_OUT = "opted_out"
    ABUSE_CLOSED = "abuse_closed"
    OFF_TOPIC_CLOSED = "off_topic_closed"  # SD-61
    CLOSED_IN_TMS = "closed_in_tms"
    HANDED_OVER = "handed_over"


class HandoverReason(StrEnum):
    NO_REPLY = "no_reply"
    TRIES_EXHAUSTED = "tries_exhausted"
    WRITE_UNRESOLVED = "write_unresolved"
    CHANGE_REQUEST = "change_request"
    CALLBACK_REQUEST = "callback_request"  # SD-34
    NO_ALLOWED_ACTION = "no_allowed_action"
    NOT_FIXABLE = "not_fixable"  # the customer cannot fix the reason (SD-60)
    WRONG_NUMBER = "wrong_number"  # SD-62
    OTHER_REQUEST = "other_request"  # about this delivery, but the agent has no action for it (SD-60)


class Action(StrEnum):
    REATTEMPT = "reattempt"
    ADDRESS = "address"
    PAYMENT_MODE = "payment_mode"
    RTO = "rto"
    OPT_OUT = "opt_out"


class WriteStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    CONFIRMED = "confirmed"
    RECONCILED = "reconciled"
    REJECTED = "rejected"
    FAILED = "failed"


class Priority(IntEnum):
    P0 = 0
    P1 = 1
    P2 = 2
    P3 = 3


class Slot(StrEnum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"


class Source(StrEnum):
    INGESTION = "ingestion"
    AGENT = "agent"
    HUMAN = "human"
    TMS = "tms"
    SYSTEM = "system"


class TimelineType(StrEnum):
    # LLD 01 section 1.10
    NDR_INGESTED = "NDR_INGESTED"
    NDR_CLOSED_IN_TMS = "NDR_CLOSED_IN_TMS"
    CONVERSATION_OPENED = "CONVERSATION_OPENED"
    CONVERSATION_RESUMED = "CONVERSATION_RESUMED"
    CONVERSATION_CLOSED = "CONVERSATION_CLOSED"
    MESSAGE_IN = "MESSAGE_IN"
    MESSAGE_OUT = "MESSAGE_OUT"
    MESSAGE_DELIVERY = "MESSAGE_DELIVERY"
    MESSAGE_BLOCKED = "MESSAGE_BLOCKED"
    LLM_CALL = "LLM_CALL"
    REASON_READ = "REASON_READ"
    INTENT = "INTENT"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    CONFIRM_REQUESTED = "CONFIRM_REQUESTED"
    CONFIRMED = "CONFIRMED"
    WRITE_REQUESTED = "WRITE_REQUESTED"
    WRITE_REFUSED = "WRITE_REFUSED"
    WRITE_ATTEMPT = "WRITE_ATTEMPT"
    WRITE_CONFIRMED = "WRITE_CONFIRMED"
    WRITE_REPLAYED = "WRITE_REPLAYED"
    WRITE_REJECTED = "WRITE_REJECTED"
    WRITE_RECONCILED = "WRITE_RECONCILED"
    WRITE_FAILED = "WRITE_FAILED"
    REMINDER_SENT = "REMINDER_SENT"
    HANDED_OVER = "HANDED_OVER"
    TAKEOVER = "TAKEOVER"
    HANDBACK = "HANDBACK"
    OPTED_OUT = "OPTED_OUT"
    ABUSE_FLAGGED = "ABUSE_FLAGGED"
    GUARDRAIL_TRIPPED = "GUARDRAIL_TRIPPED"
    OPS_RESOLVED = "OPS_RESOLVED"


class AlertKind(StrEnum):
    # LLD 01 section 1.10
    FEED_ORDER_VIOLATION = "feed_order_violation"
    FEED_ID_PATTERN_CHANGED = "feed_id_pattern_changed"
    FEED_COUNT_MISMATCH = "feed_count_mismatch"
    FEED_ITEMS_PARKED = "feed_items_parked"
    FEED_CLOSURES_HELD = "feed_closures_held"
    FEED_READ_FAILING = "feed_read_failing"
    NDR_REOPENED = "ndr_reopened"
    SWEEP_CYCLE_OVERRUN = "sweep_cycle_overrun"
    WORKER_STALE = "worker_stale"
    WRITES_FAILED = "writes_failed"
    JOBS_DEAD = "jobs_dead"
    JOBS_BACKLOG = "jobs_backlog"
    LEASE_LOST = "lease_lost"
    TMS_AUTH_FAILED = "tms_auth_failed"
    TMS_SCHEMA_MISMATCH = "tms_schema_mismatch"
    TMS_VALIDATION_MISMATCH = "tms_validation_mismatch"
    TMS_WRITE_CLIENT_ERROR = "tms_write_client_error"
    LLM_MISCONFIGURED = "llm_misconfigured"
    DRAFT_UNREADABLE = "draft_unreadable"
    GUARDRAIL_TEMPLATE_BLOCK = "guardrail_template_block"


class JobKind(StrEnum):
    # LLD 04 section 1.1
    PROCESS_INBOUND = "process_inbound"
    SEND_MESSAGE = "send_message"
    WRITE_SETTLED = "write_settled"
    STOP_PLAN = "stop_plan"
    WRITE_RETRY = "write_retry"
    FIRST_CONTACT = "first_contact"
    NDR_CLOSED = "ndr_closed"
    REMINDER = "reminder"
    HANDOVER = "handover"
