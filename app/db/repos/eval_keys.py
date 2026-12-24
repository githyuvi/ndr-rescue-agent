"""Stored graders' keys, sealed (LLD 02 section 3.7). The caller seals and opens them."""

from datetime import datetime

from app.db.tx import Tx, affected


class EvalKeyRepo:
    async def save(self, tx: Tx, conversation_id: str, key_enc: bytes, expires_at: datetime) -> None:
        await tx.execute(
            "INSERT INTO eval_key (conversation_id, key_enc, expires_at) VALUES ($1, $2, $3) "
            "ON CONFLICT (conversation_id) DO UPDATE "
            "SET key_enc = excluded.key_enc, expires_at = excluded.expires_at",
            conversation_id,
            key_enc,
            expires_at,
        )

    async def use(self, tx: Tx, conversation_id: str, now: datetime, expires_at: datetime) -> bytes | None:
        """The sealed key, with its expiry moved on. None when there is none or it has expired."""
        value = await tx.fetchval(
            "UPDATE eval_key SET expires_at = $3 "
            "WHERE conversation_id = $1 AND expires_at > $2 RETURNING key_enc",
            conversation_id,
            now,
            expires_at,
        )
        return None if value is None else bytes(value)

    async def delete_expired(self, tx: Tx, now: datetime) -> int:
        return affected(await tx.execute("DELETE FROM eval_key WHERE expires_at <= $1", now))
