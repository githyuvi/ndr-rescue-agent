"""NOTIFY events: ids and status only, never PII (HLD sections 3.8 and 4.5)."""

import json
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.core.enums import AlertKind, JobKind, Mode, State, WriteStatus

RESCUE_EVENTS = "rescue_events"  # console SSE
CHAT_EVENTS = "chat_events"  # customer chat SSE
JOB_READY = "job_ready"
POLL_HINT = "poll_hint"
BRAND_CONFIG = "brand_config"

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-:.]{1,64}$")]


class ChangeEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    channel: ClassVar[str] = RESCUE_EVENTS

    def payload(self) -> str:
        return json.dumps(self.model_dump(mode="json"), separators=(",", ":"))


class ConversationUpdated(ChangeEvent):
    type: Literal["conversation.updated"] = "conversation.updated"
    conversation_id: Id
    state: State | None = None
    mode: Mode | None = None


class MessageCreated(ChangeEvent):
    type: Literal["message.created"] = "message.created"
    conversation_id: Id
    message_id: Id


class WriteUpdated(ChangeEvent):
    type: Literal["write.updated"] = "write.updated"
    conversation_id: Id
    write_id: Id
    status: WriteStatus


class AlertChanged(ChangeEvent):
    type: Literal["alert.raised", "alert.cleared"]
    kind: AlertKind


class ChatMessageEvent(ChangeEvent):
    """contact_key: the first 16 hex characters of the contact's phone hash, never the number."""

    channel: ClassVar[str] = CHAT_EVENTS
    contact_key: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{16}$")]
    conversation_id: Id
    message_id: Id


class JobReady(ChangeEvent):
    channel: ClassVar[str] = JOB_READY
    kind: JobKind

    def payload(self) -> str:
        return self.kind.value


class PollHint(ChangeEvent):
    channel: ClassVar[str] = POLL_HINT

    def payload(self) -> str:
        return ""


class BrandConfigChanged(ChangeEvent):
    channel: ClassVar[str] = BRAND_CONFIG
    brand: str

    def payload(self) -> str:
        return self.brand
