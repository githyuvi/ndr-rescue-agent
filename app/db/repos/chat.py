"""The customer's own threads (LLD 10 sections 3.2 and 3.5).

Every query is limited to one contact: our tenant, their phone hash, and the web chat channel.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.db.tx import Tx


class ThreadRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    brand: str
    item: str
    open: bool
    mode: str = "agent"  # "human" while a desk user has the conversation
    last_text: str | None
    last_at: datetime | None
    unread: int


class ChatRepo:
    async def threads(self, tx: Tx, tenant_ref: str, phone_hash: bytes) -> list[ThreadRow]:
        """Newest first. A conversation with nothing visible yet is listed too, unless it ended or went to
        the desk before we wrote (SD-60): an empty thread would look as if an answer were coming."""
        records = await tx.fetch(
            "SELECT c.id, n.brand, coalesce(n.items->0->>'name', '') AS item, "
            "(c.state <> 'CLOSED' OR c.mode = 'human') AS open, c.mode, "
            "last.text AS last_text, last.created_at AS last_at, "
            "(SELECT count(*) FROM message u WHERE u.conversation_id = c.id AND u.direction = 'out' "
            "AND u.delivery IN ('sent','delivered')) AS unread "
            "FROM customer_contact k "
            "JOIN ndr_event n ON n.contact_id = k.id "
            "JOIN conversation c ON c.tenant_ref = n.tenant_ref AND c.ndr_id = n.ndr_id "
            "LEFT JOIN LATERAL (SELECT m.text, m.created_at FROM message m WHERE m.conversation_id = c.id "
            "AND (m.direction = 'in' OR m.delivery IN ('sent','delivered','read')) "
            "ORDER BY m.created_at DESC, m.id DESC LIMIT 1) last ON true "
            "WHERE k.tenant_ref = $1 AND k.phone_hash = $2 AND c.channel = 'webchat' "
            "AND (last.created_at IS NOT NULL OR c.opened_at IS NOT NULL OR c.state = 'NEW') "
            "ORDER BY coalesce(last.created_at, c.created_at) DESC, c.id DESC",
            tenant_ref,
            phone_hash,
        )
        return [ThreadRow.model_validate(dict(r)) for r in records]

    async def owns(self, tx: Tx, conversation_id: str, tenant_ref: str, phone_hash: bytes) -> bool:
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM conversation c "
            "JOIN ndr_event n ON n.tenant_ref = c.tenant_ref AND n.ndr_id = c.ndr_id "
            "JOIN customer_contact k ON k.id = n.contact_id "
            "WHERE c.id = $1 AND c.channel = 'webchat' AND k.tenant_ref = $2 AND k.phone_hash = $3)",
            conversation_id,
            tenant_ref,
            phone_hash,
        )
