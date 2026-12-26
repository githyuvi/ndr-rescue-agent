"""SQL of the raw-PII purge (LLD 01 section 3.6, SD-26). Only app.jobs.purge uses it.

A conversation is *stale* when it was resolved or last updated before the date, no turn holds its
lease and no write of our own key is still to be sent (its payload would otherwise be masked
before the TMS got it). ``$1`` is the date in every statement.
"""

from datetime import datetime
from typing import Any

from app.db.tx import Tx, affected

_OLD = "(coalesce(c.resolved_at < $1, false) OR c.updated_at < $1)"
_BUSY = (
    "(coalesce(c.lease_until > now(), false) OR EXISTS (SELECT 1 FROM write_action w "
    "WHERE w.conversation_id = c.id AND w.key_ref = 'own' AND w.status IN ('pending','sent')))"
)
_STALE = f"({_OLD} AND NOT {_BUSY})"
# An NDR with no conversation is judged by when it was last seen.
_NDR_STALE = (
    "(NOT EXISTS (SELECT 1 FROM conversation c WHERE c.tenant_ref = n.tenant_ref AND c.ndr_id = n.ndr_id "
    f"AND NOT {_STALE}) AND (EXISTS (SELECT 1 FROM conversation c WHERE c.tenant_ref = n.tenant_ref "
    "AND c.ndr_id = n.ndr_id) OR greatest(n.first_seen_at, n.last_seen_open_at, n.closed_seen_at) < $1))"
)


class PurgeRepo:
    async def stale_conversations(self, tx: Tx, before: datetime, after_id: str, limit: int) -> list[Any]:
        """One batch, locked, in id order, with what the masker needs to know."""
        return await tx.fetch(
            "SELECT c.id, c.flow, c.draft_enc, n.address_enc, k.name_enc, k.phone_enc "
            "FROM conversation c "
            "JOIN ndr_event n ON n.tenant_ref = c.tenant_ref AND n.ndr_id = c.ndr_id "
            "JOIN customer_contact k ON k.id = n.contact_id "
            f"WHERE c.id > $2 AND {_STALE} ORDER BY c.id LIMIT $3 FOR UPDATE OF c",
            before,
            after_id,
            limit,
        )

    async def count_busy(self, tx: Tx, before: datetime) -> int:
        """Old enough, but left alone because it is still in use."""
        return await tx.fetchval(f"SELECT count(*) FROM conversation c WHERE {_OLD} AND {_BUSY}", before)

    async def clear_draft(self, tx: Tx, conversation_id: str) -> None:
        await tx.execute("UPDATE conversation SET draft_enc = NULL WHERE id = $1", conversation_id)

    async def messages(self, tx: Tx, conversation_id: str) -> list[Any]:
        return await tx.fetch(
            "SELECT id, text FROM message WHERE conversation_id = $1 AND text IS NOT NULL", conversation_id
        )

    async def unlinked_messages(self, tx: Tx, before: datetime) -> list[Any]:
        """From unknown senders: nothing is known about them, so nothing can be masked."""
        return await tx.fetch(
            "SELECT id, text FROM message WHERE conversation_id IS NULL AND text IS NOT NULL "
            "AND created_at < $1",
            before,
        )

    async def set_message_text(self, tx: Tx, message_id: str, text: str) -> None:
        await tx.execute("UPDATE message SET text = $2 WHERE id = $1", message_id, text)

    async def drop_message_values(self, tx: Tx, conversation_id: str) -> None:
        """The values a template was filled with, such as an address. They repeat what the text says."""
        await tx.execute(
            "UPDATE message SET content = content - 'params' "
            "WHERE conversation_id = $1 AND content ? 'params'",
            conversation_id,
        )

    async def address_writes(self, tx: Tx, conversation_id: str) -> list[Any]:
        """The only write payload that holds customer data."""
        return await tx.fetch(
            "SELECT id, payload_enc FROM write_action WHERE conversation_id = $1 AND action = 'address'",
            conversation_id,
        )

    async def set_write_payload(self, tx: Tx, write_id: str, payload_enc: bytes) -> None:
        await tx.execute("UPDATE write_action SET payload_enc = $2 WHERE id = $1", write_id, payload_enc)

    async def stale_ndrs(self, tx: Tx, before: datetime, after: tuple[str, str], limit: int) -> list[Any]:
        return await tx.fetch(
            "SELECT n.tenant_ref, n.ndr_id, n.address_enc, n.reason_code, n.courier_remark, "
            "k.name_enc, k.phone_enc "
            "FROM ndr_event n JOIN customer_contact k ON k.id = n.contact_id "
            f"WHERE (n.tenant_ref, n.ndr_id) > ($2, $3) AND {_NDR_STALE} "
            "ORDER BY n.tenant_ref, n.ndr_id LIMIT $4 FOR UPDATE OF n",
            before,
            *after,
            limit,
        )

    async def set_ndr(
        self,
        tx: Tx,
        tenant_ref: str,
        ndr_id: str,
        address_enc: bytes,
        reason_code: str,
        courier_remark: str | None,
    ) -> None:
        await tx.execute(
            "UPDATE ndr_event SET address_enc = $3, reason_code = $4, courier_remark = $5 "
            "WHERE tenant_ref = $1 AND ndr_id = $2",
            tenant_ref,
            ndr_id,
            address_enc,
            reason_code,
            courier_remark,
        )

    async def drop_parked(self, tx: Tx, before: datetime) -> int:
        """Feed records that were never stored. The feed parks one again if it still sends it."""
        return affected(await tx.execute("DELETE FROM feed_item_parked WHERE last_seen_at < $1", before))

    async def stale_contacts(self, tx: Tx, before: datetime, after_id: str, limit: int) -> list[Any]:
        """Contacts with nothing newer than the date. The phone hash and the opt-out stay."""
        return await tx.fetch(
            "SELECT k.id, k.name_enc, k.phone_enc FROM customer_contact k WHERE k.id > $2 "
            "AND k.created_at < $1 AND NOT EXISTS (SELECT 1 FROM ndr_event n WHERE n.contact_id = k.id "
            f"AND NOT {_NDR_STALE}) ORDER BY k.id LIMIT $3 FOR UPDATE",
            before,
            after_id,
            limit,
        )

    async def set_contact(self, tx: Tx, contact_id: str, name_enc: bytes, phone_enc: bytes) -> None:
        await tx.execute(
            "UPDATE customer_contact SET name_enc = $2, phone_enc = $3 WHERE id = $1",
            contact_id,
            name_enc,
            phone_enc,
        )
