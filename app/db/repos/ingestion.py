"""Poll state, one row per tenant (LLD 03)."""

from app.core.records import PollStateRow
from app.db.tx import Tx

_FIELDS = tuple(name for name in PollStateRow.model_fields if name != "updated_at")


class PollStateRepo:
    async def get(self, tx: Tx, tenant_ref: str) -> PollStateRow | None:
        record = await tx.fetchrow("SELECT * FROM poll_state WHERE tenant_ref = $1", tenant_ref)
        return None if record is None else PollStateRow.model_validate(dict(record))

    async def save(self, tx: Tx, state: PollStateRow) -> None:
        """Insert or replace the whole row."""
        columns = ", ".join(_FIELDS)
        marks = ", ".join(f"${i}" for i in range(1, len(_FIELDS) + 1))
        updates = ", ".join(f"{name} = excluded.{name}" for name in _FIELDS[1:])
        await tx.execute(
            f"INSERT INTO poll_state ({columns}) VALUES ({marks}) "
            f"ON CONFLICT (tenant_ref) DO UPDATE SET {updates}, updated_at = now()",
            *[getattr(state, name) for name in _FIELDS],
        )
