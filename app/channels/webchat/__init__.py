"""The web chat (SD-16). "Sending" makes the stored message visible in the customer's inbox."""

from app.core.channels import ChannelCapabilities
from app.core.deadline import Deadline
from app.core.enums import ChannelName
from app.core.records import ConversationRef
from app.db.tx import Tx
from app.recorder.events import ChatMessageEvent
from app.recorder.recorder import Recorder

from ..port import OutboundContent, SendReceipt

WEBCHAT = ChannelName("webchat")
CAPABILITIES = ChannelCapabilities(
    can_initiate=True,
    session_window=None,
    supports_templates=False,
    delivery_receipts=frozenset({"delivered", "read"}),
    max_text_chars=2000,
    pickup_delivery=False,
)


def contact_key(phone_hash: bytes) -> str:
    """Names a contact on the chat_events channel without carrying the number (LLD 09 §3.4)."""
    return phone_hash.hex()[:16]


class WebChatProvider:
    name = WEBCHAT
    capabilities = CAPABILITIES

    def __init__(self, recorder: Recorder) -> None:
        self._recorder = recorder

    async def send(
        self, conversation: ConversationRef, content: OutboundContent, *, deadline: Deadline
    ) -> SendReceipt:
        return SendReceipt(external_id=None, delivery="sent")

    async def on_sent(
        self, tx: Tx, conversation: ConversationRef, message_id: str, *, contact_key: str
    ) -> None:
        await self._recorder.notify(
            tx,
            ChatMessageEvent(
                contact_key=contact_key,
                conversation_id=conversation.conversation_id,
                message_id=message_id,
            ),
        )
