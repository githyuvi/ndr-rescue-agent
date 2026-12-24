"""The provider-neutral channel port (LLD 09 §1, §2).

A provider's ``send`` is called only by app.outbound.gate (I3).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from app.core.channels import ChannelCapabilities
from app.core.deadline import Deadline
from app.core.enums import ChannelName, Language
from app.core.records import ConversationRef
from app.db.tx import Tx

__all__ = [
    "ChannelCapabilities",
    "ChannelError",
    "ChannelName",
    "ChannelProvider",
    "InboundMessage",
    "OutboundContent",
    "SendReceipt",
    "TemplateContent",
    "TextContent",
]


@dataclass(frozen=True)
class TextContent:
    body: str


@dataclass(frozen=True)
class TemplateContent:
    """Used only by providers with supports_templates."""

    key: str
    language: Language
    params: tuple[str, ...]
    rendered: str


OutboundContent = TextContent | TemplateContent


@dataclass(frozen=True)
class SendReceipt:
    external_id: str | None
    delivery: Literal["sent", "awaiting_pickup"]


ChannelErrorKind = Literal["provider_down", "recipient_unreachable", "bad_content", "unknown"]


class ChannelError(Exception):
    """Carries no message text: the kind is all that is stored."""

    def __init__(self, kind: ChannelErrorKind, *, retryable: bool) -> None:
        super().__init__(kind)
        self.kind: ChannelErrorKind = kind
        self.retryable = retryable
        self.code = kind  # read by the job queue's error label


@dataclass(frozen=True)
class InboundMessage:
    channel: ChannelName
    conversation_id: str  # the customer picks the thread, so there is no routing guess
    client_message_id: str  # from the client: dedupes a double submit
    text: str
    sent_at: datetime


class ChannelProvider(Protocol):
    name: ChannelName
    capabilities: ChannelCapabilities

    async def send(
        self, conversation: ConversationRef, content: OutboundContent, *, deadline: Deadline
    ) -> SendReceipt:
        """Hand the message to the platform. Raises ChannelError."""
        ...

    async def on_sent(
        self, tx: Tx, conversation: ConversationRef, message_id: str, *, contact_key: str
    ) -> None:
        """Runs in the transaction that marks the message sent: database work only."""
        ...
