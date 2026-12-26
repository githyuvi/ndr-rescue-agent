"""Customer contacts and the suppression flag (LLD 01 section 2.1)."""

from typing import Any

from app.core.crypto import Crypto, normalise_phone
from app.core.ids import new_ulid
from app.core.records import ContactRow
from app.db.errors import NotFound
from app.db.tx import Tx, affected

_COLUMNS = "*, phone_enc AS phone, name_enc AS name"


def _row(record: Any) -> ContactRow | None:
    return None if record is None else ContactRow.model_validate(dict(record))


class ContactRepo:
    def __init__(self, crypto: Crypto) -> None:
        self._crypto = crypto

    async def upsert(
        self, tx: Tx, tenant_ref: str, phone_e164: str, name: str, preferred_language: str | None
    ) -> ContactRow:
        """One contact per tenant and phone. The opt-out flag is never changed here, and a language
        that was not given does not replace a known one.

        Raises ValueError for a phone number that is not an Indian mobile.
        """
        phone = normalise_phone(phone_e164)
        record = await tx.fetchrow(
            "INSERT INTO customer_contact "
            "(id, tenant_ref, phone_hash, phone_enc, name_enc, preferred_language) "
            "VALUES ($1, $2, $3, $4, $5, $6) "
            "ON CONFLICT (tenant_ref, phone_hash) DO UPDATE SET name_enc = excluded.name_enc, "
            "phone_enc = excluded.phone_enc, preferred_language = "
            "coalesce(nullif(btrim(excluded.preferred_language), ''), customer_contact.preferred_language) "
            f"RETURNING {_COLUMNS}",
            new_ulid(),
            tenant_ref,
            self._crypto.lookup_hash(phone),
            self._crypto.seal(phone),
            self._crypto.seal(name),
            preferred_language,
        )
        return _row(record)

    async def get(self, tx: Tx, contact_id: str) -> ContactRow:
        row = _row(await tx.fetchrow(f"SELECT {_COLUMNS} FROM customer_contact WHERE id = $1", contact_id))
        if row is None:
            raise NotFound("contact not found")
        return row

    async def set_opted_out(self, tx: Tx, contact_id: str) -> bool:
        """True when it changed."""
        tag = await tx.execute(
            "UPDATE customer_contact SET opted_out = true, opted_out_at = now() "
            "WHERE id = $1 AND NOT opted_out",
            contact_id,
        )
        return affected(tag) == 1

    async def get_fresh_opt_out(self, tx: Tx, contact_id: str) -> bool:
        """The gate's read (I3). An unknown contact counts as opted out."""
        value = await tx.fetchval("SELECT opted_out FROM customer_contact WHERE id = $1", contact_id)
        return True if value is None else value
