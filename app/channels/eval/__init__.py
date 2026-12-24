"""The graders' channel: no network. The eval hook picks the replies up (LLD 09 §3.7)."""

from app.core.channels import ChannelCapabilities
from app.core.deadline import Deadline
from app.core.enums import ChannelName
from app.core.records import ConversationRef
from app.db.tx import Tx

from ..port import OutboundContent, SendReceipt

EVAL = ChannelName("eval")
CAPABILITIES = ChannelCapabilities(
    can_initiate=True,
    session_window=None,
    supports_templates=False,
    delivery_receipts=frozenset(),
    max_text_chars=2000,
    pickup_delivery=True,
)


class EvalProvider:
    name = EVAL
    capabilities = CAPABILITIES

    async def send(
        self, conversation: ConversationRef, content: OutboundContent, *, deadline: Deadline
    ) -> SendReceipt:
        return SendReceipt(external_id=None, delivery="awaiting_pickup")

    async def on_sent(
        self, tx: Tx, conversation: ConversationRef, message_id: str, *, contact_key: str
    ) -> None:
        return None
