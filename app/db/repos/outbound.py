"""What the outbound gate and the inbound router read about a conversation and its contact
(LLD 09 §3.3, §3.5).

Lock order, everywhere: the conversation row first, then the contact row.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.enums import ChannelName, Mode
from app.core.records import ConversationRef
from app.db.errors import NotFound
from app.db.tx import Tx


class SendContext(BaseModel):
    model_config = ConfigDict(frozen=True)

    conversation_id: str
    tenant_ref: str
    ndr_id: str
    awb: str
    channel: ChannelName
    mode: Mode
    last_inbound_at: datetime | None
    contact_id: str
    opted_out: bool
    phone_hash: bytes = Field(repr=False)

    @property
    def ref(self) -> ConversationRef:
        return ConversationRef(self.conversation_id, self.tenant_ref, self.ndr_id, self.awb)


class OutboundRepo:
    async def context(self, tx: Tx, conversation_id: str, *, lock: bool = False) -> SendContext:
        """With ``lock``, a takeover or a STOP waits until this transaction ends, and the values
        read are the latest committed ones. Raises NotFound."""
        conversation = await tx.fetchrow(
            "SELECT id AS conversation_id, tenant_ref, ndr_id, channel, mode, last_inbound_at "
            "FROM conversation WHERE id = $1" + (" FOR NO KEY UPDATE" if lock else ""),
            conversation_id,
        )
        if conversation is None:
            raise NotFound("conversation not found")
        ndr = await tx.fetchrow(
            "SELECT awb, contact_id FROM ndr_event WHERE tenant_ref = $1 AND ndr_id = $2",
            conversation["tenant_ref"],
            conversation["ndr_id"],
        )
        contact = await tx.fetchrow(
            "SELECT opted_out, phone_hash FROM customer_contact WHERE id = $1"
            + (" FOR NO KEY UPDATE" if lock else ""),
            ndr["contact_id"],
        )
        return SendContext(**dict(conversation), **dict(ndr), **dict(contact))

    async def lock_message(self, tx: Tx, message_id: str) -> None:
        """So that two senders of one message take turns."""
        await tx.execute("SELECT 1 FROM message WHERE id = $1 FOR UPDATE", message_id)

    async def anything_exchanged(self, tx: Tx, conversation_id: str) -> bool:
        """Has a message already gone either way in this conversation?"""
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM message WHERE conversation_id = $1 AND (direction = 'in' "
            "OR delivery IN ('sent','delivered','read','awaiting_pickup')))",
            conversation_id,
        )
