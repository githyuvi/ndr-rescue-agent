"""Brand config, ops users and sessions (LLD 01 section 1.1, LLD 07 §3.4, LLD 10 §3.1, §3.2)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.tx import Tx, affected

DEFAULT_BRAND = "_default"


class BrandRow(BaseModel):
    model_config = ConfigDict(frozen=True)
    brand: str
    tone: str
    languages: tuple[str, ...]
    allowed_actions: tuple[str, ...]
    ops_contact: str
    updated_at: datetime
    updated_by: str | None


class UserRow(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int
    username: str
    password_hash: str = Field(repr=False)
    role: Literal["desk", "ops_lead"]
    disabled: bool
    created_at: datetime


class CustomerSessionRow(BaseModel):
    model_config = ConfigDict(frozen=True)
    tenant_ref: str
    phone_hash: bytes = Field(repr=False)
    expires_at: datetime


def _brand(record: Any) -> BrandRow | None:
    return None if record is None else BrandRow.model_validate(dict(record))


class BrandRepo:
    async def get(self, tx: Tx, brand: str) -> BrandRow | None:
        """This brand's row, else '_default', else None."""
        return _brand(
            await tx.fetchrow(
                "SELECT * FROM brand_config WHERE brand IN ($1, $2) ORDER BY (brand = $1) DESC LIMIT 1",
                brand,
                DEFAULT_BRAND,
            )
        )

    async def list_all(self, tx: Tx) -> list[BrandRow]:
        return [_brand(r) for r in await tx.fetch("SELECT * FROM brand_config ORDER BY brand")]

    async def insert_if_missing(self, tx: Tx, brand: str, ops_contact: str) -> bool:
        """Every other column takes its default. True when the row was added."""
        tag = await tx.execute(
            "INSERT INTO brand_config (brand, ops_contact) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            brand,
            ops_contact,
        )
        return affected(tag) == 1

    async def upsert(
        self,
        tx: Tx,
        *,
        brand: str,
        tone: str,
        languages: Sequence[str],
        allowed_actions: Sequence[str],
        ops_contact: str,
        updated_by: str | None,
    ) -> BrandRow:
        return _brand(
            await tx.fetchrow(
                "INSERT INTO brand_config (brand, tone, languages, allowed_actions, ops_contact, updated_by) "
                "VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT (brand) DO UPDATE SET tone = $2, languages = $3, "
                "allowed_actions = $4, ops_contact = $5, updated_by = $6, updated_at = now() RETURNING *",
                brand,
                tone,
                list(languages),
                list(allowed_actions),
                ops_contact,
                updated_by,
            )
        )


class UserRepo:
    async def upsert(self, tx: Tx, username: str, password_hash: str, role: str) -> int:
        """Usernames are stored in lower case."""
        return await tx.fetchval(
            "INSERT INTO ops_user (username, password_hash, role) VALUES (lower($1), $2, $3) "
            "ON CONFLICT (username) DO UPDATE SET password_hash = $2, role = $3 RETURNING id",
            username,
            password_hash,
            role,
        )

    async def by_username(self, tx: Tx, username: str) -> UserRow | None:
        record = await tx.fetchrow("SELECT * FROM ops_user WHERE username = lower($1)", username)
        return None if record is None else UserRow.model_validate(dict(record))

    async def get(self, tx: Tx, user_id: int) -> UserRow | None:
        record = await tx.fetchrow("SELECT * FROM ops_user WHERE id = $1", user_id)
        return None if record is None else UserRow.model_validate(dict(record))


class SessionRepo:
    """``token_hash`` is sha256 of the cookie token. The token itself is never stored."""

    async def create_ops(self, tx: Tx, token_hash: bytes, user_id: int, expires_at: datetime) -> None:
        await tx.execute(
            "INSERT INTO ops_session (token_hash, user_id, expires_at) VALUES ($1,$2,$3)",
            token_hash,
            user_id,
            expires_at,
        )

    async def ops_user_for(self, tx: Tx, token_hash: bytes, now: datetime) -> UserRow | None:
        """The user of a live session of an enabled account. Also updates last_seen_at."""
        record = await tx.fetchrow(
            "UPDATE ops_session s SET last_seen_at = $2 FROM ops_user u WHERE s.token_hash = $1 "
            "AND s.expires_at > $2 AND u.id = s.user_id AND NOT u.disabled RETURNING u.*",
            token_hash,
            now,
        )
        return None if record is None else UserRow.model_validate(dict(record))

    async def delete_ops(self, tx: Tx, token_hash: bytes) -> None:
        await tx.execute("DELETE FROM ops_session WHERE token_hash = $1", token_hash)

    async def create_customer(
        self, tx: Tx, token_hash: bytes, tenant_ref: str, phone_hash: bytes, expires_at: datetime
    ) -> None:
        await tx.execute(
            "INSERT INTO customer_session (token_hash, tenant_ref, phone_hash, expires_at) "
            "VALUES ($1,$2,$3,$4)",
            token_hash,
            tenant_ref,
            phone_hash,
            expires_at,
        )

    async def customer_for(self, tx: Tx, token_hash: bytes, now: datetime) -> CustomerSessionRow | None:
        record = await tx.fetchrow(
            "SELECT tenant_ref, phone_hash, expires_at FROM customer_session "
            "WHERE token_hash = $1 AND expires_at > $2",
            token_hash,
            now,
        )
        return None if record is None else CustomerSessionRow.model_validate(dict(record))

    async def delete_customer(self, tx: Tx, token_hash: bytes) -> None:
        await tx.execute("DELETE FROM customer_session WHERE token_hash = $1", token_hash)

    async def delete_expired(self, tx: Tx, now: datetime) -> int:
        ops = affected(await tx.execute("DELETE FROM ops_session WHERE expires_at <= $1", now))
        chat = affected(await tx.execute("DELETE FROM customer_session WHERE expires_at <= $1", now))
        return ops + chat
