"""Messages: inbound dedupe, the outbound queue and delivery status (LLD 01 section 2.1, LLD 09).

created_at uses clock_timestamp(), so that messages written in one transaction keep their order.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.core.records import (
    DeliveryStatus,
    MessageRow,
    NewInbound,
    NewOutbound,
    delivery_sources,
)
from app.db.errors import NotFound
from app.db.tx import Tx, affected

_VISIBLE = "(direction = 'in' OR delivery IN ('sent','delivered','read'))"


def _row(record: Any) -> MessageRow | None:
    return None if record is None else MessageRow.model_validate(dict(record))


def _ordered(records: Sequence[Any]) -> list[MessageRow]:
    return sorted((_row(r) for r in records), key=lambda m: (m.created_at, m.id))


class MessageRepo:
    async def insert_inbound(self, tx: Tx, m: NewInbound) -> MessageRow | None:
        """None on a duplicate (channel, external_id)."""
        return _row(
            await tx.fetchrow(
                "INSERT INTO message (id, conversation_id, channel, direction, author, kind, text, "
                "language, external_id, delivery, created_at) "
                "VALUES ($1,$2,$3,'in','customer','inbound',$4,$5,$6,'received', clock_timestamp()) "
                "ON CONFLICT (channel, external_id) WHERE external_id IS NOT NULL DO NOTHING RETURNING *",
                m.id,
                m.conversation_id,
                m.channel,
                m.text,
                m.language,
                m.external_id,
            )
        )

    async def insert_outbound(self, tx: Tx, m: NewOutbound) -> MessageRow:
        """delivery = 'queued'. The gate sends it after the commit."""
        return _row(
            await tx.fetchrow(
                "INSERT INTO message (id, conversation_id, channel, direction, author, author_user_id, "
                "kind, text, content, language, delivery, created_at) "
                "VALUES ($1,$2,$3,'out',$4,$5,$6,$7,$8,$9,'queued', clock_timestamp()) RETURNING *",
                m.id,
                m.conversation_id,
                m.channel,
                m.author,
                m.author_user_id,
                m.kind,
                m.text,
                m.content,
                m.language,
            )
        )

    async def get(self, tx: Tx, message_id: str) -> MessageRow:
        row = _row(await tx.fetchrow("SELECT * FROM message WHERE id = $1", message_id))
        if row is None:
            raise NotFound("message not found")
        return row

    async def get_by_external_id(self, tx: Tx, channel: str, external_id: str) -> MessageRow | None:
        return _row(
            await tx.fetchrow(
                "SELECT * FROM message WHERE channel = $1 AND external_id = $2", channel, external_id
            )
        )

    async def mark_sent(self, tx: Tx, message_id: str, external_id: str | None, delivery: str) -> bool:
        """``delivery`` is 'sent' or 'awaiting_pickup'. False when it was not queued."""
        tag = await tx.execute(
            "UPDATE message SET delivery = $3, external_id = coalesce($2, external_id), sent_at = now() "
            "WHERE id = $1 AND delivery = 'queued'",
            message_id,
            external_id,
            delivery,
        )
        return affected(tag) == 1

    async def mark_blocked(self, tx: Tx, message_id: str, reason: str) -> bool:
        tag = await tx.execute(
            "UPDATE message SET delivery = 'blocked', block_reason = $2 "
            "WHERE id = $1 AND delivery = 'queued'",
            message_id,
            reason,
        )
        return affected(tag) == 1

    async def mark_failed(self, tx: Tx, message_id: str, error: str) -> bool:
        """``error`` is the provider's kind and code only."""
        tag = await tx.execute(
            "UPDATE message SET delivery = 'failed', delivery_error = $2 "
            "WHERE id = $1 AND delivery = ANY($3::text[])",
            message_id,
            error,
            list(delivery_sources("failed")),
        )
        return affected(tag) == 1

    async def mark_processed(self, tx: Tx, message_id: str) -> bool:
        tag = await tx.execute(
            "UPDATE message SET processed_at = now() WHERE id = $1 AND processed_at IS NULL", message_id
        )
        return affected(tag) == 1

    async def apply_status(
        self, tx: Tx, channel: str, external_id: str, status: DeliveryStatus, error: str | None
    ) -> MessageRow | None:
        """Forward only (LLD 01 section 3.4). None when nothing changed."""
        return _row(
            await tx.fetchrow(
                "UPDATE message SET delivery = $3, delivery_error = coalesce($4, delivery_error), "
                "delivered_at = CASE WHEN $3 IN ('delivered','read') THEN coalesce(delivered_at, now()) "
                "ELSE delivered_at END "
                "WHERE channel = $1 AND external_id = $2 AND delivery = ANY($5::text[]) RETURNING *",
                channel,
                external_id,
                status,
                error,
                list(delivery_sources(status)),
            )
        )

    async def mark_delivered(
        self, tx: Tx, conversation_id: str, message_ids: Sequence[str], at: datetime
    ) -> list[MessageRow]:
        """Only sent outbound messages of this conversation. Returns those that changed."""
        return _ordered(
            await tx.fetch(
                "UPDATE message SET delivery = 'delivered', delivered_at = $3 WHERE conversation_id = $1 "
                "AND id = ANY($2::text[]) AND direction = 'out' AND delivery = 'sent' RETURNING *",
                conversation_id,
                list(message_ids),
                at,
            )
        )

    async def mark_read(
        self, tx: Tx, conversation_id: str, up_to_message_id: str, at: datetime
    ) -> list[MessageRow]:
        return _ordered(
            await tx.fetch(
                "UPDATE message SET delivery = 'read', delivered_at = coalesce(delivered_at, $3) "
                "WHERE conversation_id = $1 AND direction = 'out' AND delivery IN ('sent','delivered') "
                "AND (created_at, id) <= (SELECT created_at, id FROM message "
                "WHERE id = $2 AND conversation_id = $1) RETURNING *",
                conversation_id,
                up_to_message_id,
                at,
            )
        )

    async def take_awaiting_pickup(self, tx: Tx, conversation_id: str) -> list[MessageRow]:
        """Lock, mark delivered and return them in send order (eval pickup)."""
        return _ordered(
            await tx.fetch(
                "UPDATE message SET delivery = 'delivered', delivered_at = now() WHERE id IN "
                "(SELECT id FROM message WHERE conversation_id = $1 AND delivery = 'awaiting_pickup' "
                "FOR UPDATE) AND delivery = 'awaiting_pickup' RETURNING *",
                conversation_id,
            )
        )

    async def list_for_conversation(self, tx: Tx, conversation_id: str) -> list[MessageRow]:
        """Everything, including queued and blocked (console)."""
        records = await tx.fetch(
            "SELECT * FROM message WHERE conversation_id = $1 ORDER BY created_at, id", conversation_id
        )
        return [_row(r) for r in records]

    async def list_visible(
        self, tx: Tx, conversation_id: str, *, after: str | None = None, limit: int = 100
    ) -> list[MessageRow]:
        """What the customer may see, oldest first. ``after`` is a message id of this conversation."""
        records = await tx.fetch(
            f"SELECT * FROM message WHERE conversation_id = $1 AND {_VISIBLE} AND ($2::text IS NULL OR "
            "(created_at, id) > (SELECT created_at, id FROM message WHERE id = $2 AND conversation_id = $1)) "
            "ORDER BY created_at, id LIMIT $3",
            conversation_id,
            after,
            limit,
        )
        return [_row(r) for r in records]

    async def recent_visible(self, tx: Tx, conversation_id: str, limit: int = 4) -> list[MessageRow]:
        """The last turns, oldest first, for the masked context of the LLM."""
        return _ordered(
            await tx.fetch(
                f"SELECT * FROM message WHERE conversation_id = $1 AND {_VISIBLE} "
                "ORDER BY created_at DESC, id DESC LIMIT $2",
                conversation_id,
                limit,
            )
        )

    async def unread_count(self, tx: Tx, conversation_id: str) -> int:
        return await tx.fetchval(
            "SELECT count(*) FROM message WHERE conversation_id = $1 AND direction = 'out' "
            "AND delivery IN ('sent','delivered')",
            conversation_id,
        )

    async def has_inbound_since(self, tx: Tx, conversation_id: str, since: datetime) -> bool:
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM message WHERE conversation_id = $1 AND direction = 'in' "
            "AND created_at > $2)",
            conversation_id,
            since,
        )

    async def has_sent_kind(self, tx: Tx, conversation_id: str, kind: str) -> bool:
        """Was a message of this kind already sent in this conversation? (gate: one reminder)"""
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM message WHERE conversation_id = $1 AND kind = $2 "
            "AND delivery IN ('sent','delivered','read','awaiting_pickup'))",
            conversation_id,
            kind,
        )

    async def stop_confirm_sent_to_contact(self, tx: Tx, contact_id: str) -> bool:
        """The gate lets exactly one STOP confirmation through per contact."""
        return await tx.fetchval(
            "SELECT EXISTS (SELECT 1 FROM message m JOIN conversation c ON c.id = m.conversation_id "
            "JOIN ndr_event n USING (tenant_ref, ndr_id) WHERE n.contact_id = $1 "
            "AND m.kind = 'stop_confirm' AND m.delivery IN ('sent','delivered','read','awaiting_pickup'))",
            contact_id,
        )

    async def stale_queued(self, tx: Tx, older_than_s: float = 60) -> list[MessageRow]:
        """Queued for longer than this: recovery gives them a send job (LLD 04 section 3.5)."""
        records = await tx.fetch(
            "SELECT * FROM message WHERE delivery = 'queued' "
            "AND created_at < now() - make_interval(secs => $1) ORDER BY created_at, id",
            float(older_than_s),
        )
        return [_row(r) for r in records]
