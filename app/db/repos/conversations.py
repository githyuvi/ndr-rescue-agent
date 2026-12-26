"""Conversations: reads, the lease, the fenced commit and takeover (LLD 01 sections 2.1, 3.1, 3.2)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.core.enums import Mode, Outcome, State
from app.core.records import ConversationChanges, ConversationRow, LeaseGrant, NewConversation
from app.db.errors import FencingLost, NotFound
from app.db.tx import Tx, affected

_SELECT = "SELECT c.*, c.draft_enc AS draft FROM conversation c"
_RETURNING = "RETURNING *, draft_enc AS draft"


@dataclass(frozen=True)
class ConversationFilter:
    """Console list filters (LLD 10 section 3.8). None means: do not filter."""

    state: State | None = None
    outcome: Outcome | None = None
    reason_code: str | None = None  # the TMS value, or the reason it was understood as
    brand: str | None = None
    language: str | None = None
    mode: Mode | None = None
    needs_ops: bool | None = None
    is_new: bool | None = None
    assigned_to: int | None = None
    channel: str | None = None
    q: str | None = None  # exact AWB or ndr_id


def _row(record: Any) -> ConversationRow | None:
    return None if record is None else ConversationRow.model_validate(dict(record))


class ConversationRepo:
    async def get(self, tx: Tx, conversation_id: str) -> ConversationRow:
        row = _row(await tx.fetchrow(f"{_SELECT} WHERE c.id = $1", conversation_id))
        if row is None:
            raise NotFound("conversation not found")
        return row

    async def get_active_for_ndr(self, tx: Tx, tenant_ref: str, ndr_id: str) -> ConversationRow | None:
        return _row(
            await tx.fetchrow(
                f"{_SELECT} WHERE c.tenant_ref = $1 AND c.ndr_id = $2 AND c.state <> 'CLOSED'",
                tenant_ref,
                ndr_id,
            )
        )

    async def insert(self, tx: Tx, row: NewConversation) -> ConversationRow | None:
        """None when this NDR already has an active conversation. The transaction stays usable."""
        return _row(
            await tx.fetchrow(
                "INSERT INTO conversation "
                "(id, tenant_ref, ndr_id, channel, flow, state, language, draft_enc) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8) "
                "ON CONFLICT (tenant_ref, ndr_id) WHERE state <> 'CLOSED' DO NOTHING " + _RETURNING,
                row.id,
                row.tenant_ref,
                row.ndr_id,
                row.channel,
                row.flow,
                row.state,
                row.language,
                row.draft.blob if row.draft else None,
            )
        )

    # ----- lease and fenced commit: only app.conversation may call these (I4) -----

    async def try_acquire_lease(
        self, tx: Tx, conversation_id: str, owner: str, ttl_s: float
    ) -> LeaseGrant | None:
        """None when someone else holds the lease. Run it in its own short transaction."""
        token = await tx.fetchval(
            "UPDATE conversation SET lease_owner = $2, lease_token = lease_token + 1, "
            "lease_until = now() + make_interval(secs => $3) "
            "WHERE id = $1 AND (lease_until IS NULL OR lease_until < now()) RETURNING lease_token",
            conversation_id,
            owner,
            float(ttl_s),
        )
        return None if token is None else LeaseGrant(conversation_id, owner, token)

    async def commit_fenced(
        self, tx: Tx, conversation_id: str, lease: LeaseGrant, changes: ConversationChanges
    ) -> int:
        """Write the set fields if the lease is still ours. Returns the new version."""
        values: list[Any] = [conversation_id, lease.owner, lease.token]
        sets = ["version = version + 1", "updated_at = now()"]
        for name in sorted(changes.model_fields_set):
            value = getattr(changes, name)
            column = name
            if name == "draft":
                column, value = "draft_enc", value.blob if value else None
            elif name == "stop_plan" and value is not None:
                value = value.model_dump(mode="json")
            elif name == "declined" and value is not None:
                value = list(value)
            values.append(value)
            sets.append(f"{column} = ${len(values)}")  # column names come from the model, never from input
        version = await tx.fetchval(
            f"UPDATE conversation SET {', '.join(sets)} "
            "WHERE id = $1 AND lease_owner = $2 AND lease_token = $3 RETURNING version",
            *values,
        )
        if version is None:
            raise FencingLost("lease lost", conversation_id=conversation_id)
        return version

    async def release_lease(self, tx: Tx, conversation_id: str, lease: LeaseGrant) -> None:
        """Does nothing when the lease is no longer ours."""
        await tx.execute(
            "UPDATE conversation SET lease_owner = NULL, lease_until = NULL "
            "WHERE id = $1 AND lease_owner = $2 AND lease_token = $3",
            conversation_id,
            lease.owner,
            lease.token,
        )

    # ----- columns that are not conversation state, or need no lease -----

    async def set_mode(
        self,
        tx: Tx,
        conversation_id: str,
        *,
        expected_version: int | None,
        mode: Mode,
        assigned_to: int | None,
        allow_from_user: int | None,
    ) -> int | None:
        """Takeover and handback (LLD 10 section 3.4). Returns the new version, or None if refused.

        A conversation in human mode changes only for ``allow_from_user``; pass None to allow any
        (an ops lead). ``expected_version`` None skips the version check.
        """
        return await tx.fetchval(
            "UPDATE conversation SET mode = $2, assigned_to = $3, version = version + 1, updated_at = now() "
            "WHERE id = $1 AND ($4::int IS NULL OR version = $4) "
            "AND (mode = 'agent' OR $5::bigint IS NULL OR assigned_to = $5) RETURNING version",
            conversation_id,
            mode,
            assigned_to,
            expected_version,
            allow_from_user,
        )

    async def record_inbound_at(self, tx: Tx, conversation_id: str, at: datetime) -> None:
        await tx.execute(
            "UPDATE conversation SET last_inbound_at = greatest(last_inbound_at, $2), "
            "last_message_at = now(), updated_at = now() WHERE id = $1",
            conversation_id,
            at,
        )

    async def record_message_at(self, tx: Tx, conversation_id: str) -> None:
        await tx.execute(
            "UPDATE conversation SET last_message_at = now(), updated_at = now() WHERE id = $1",
            conversation_id,
        )

    async def set_first_contact_at(self, tx: Tx, conversation_id: str, at: datetime) -> bool:
        """Only the first call has an effect (SD-23)."""
        tag = await tx.execute(
            "UPDATE conversation SET first_contact_at = $2, updated_at = now() "
            "WHERE id = $1 AND first_contact_at IS NULL",
            conversation_id,
            at,
        )
        return affected(tag) == 1

    async def list_page(
        self, tx: Tx, where: ConversationFilter, *, after: tuple[datetime, str] | None, limit: int
    ) -> list[ConversationRow]:
        """Newest first by (updated_at, id). ``after`` is the last row of the previous page."""
        clauses: list[str] = ["TRUE"]
        values: list[Any] = []

        def add(clause: str, *args: Any) -> None:
            start = len(values)
            values.extend(args)
            clauses.append(clause.format(*[f"${start + i + 1}" for i in range(len(args))]))

        for column, value in (
            ("c.state", where.state),
            ("c.outcome", where.outcome),
            ("c.language", where.language),
            ("c.mode", where.mode),
            ("c.needs_ops", where.needs_ops),
            ("c.assigned_to", where.assigned_to),
            ("c.channel", where.channel),
            ("n.brand", where.brand),
            ("n.is_new", where.is_new),
        ):
            if value is not None:
                add(column + " = {}", value)
        if where.reason_code is not None:
            # as the TMS sent it, one of our codes in another spelling, or what the code was read as (SD-58)
            spelled = r"upper(trim(both '_' from regexp_replace(n.reason_code, '[\s_-]+', '_', 'g')))"
            add(
                "(n.reason_code = {0} OR c.understood_reason = {0} OR " + spelled + " = {0})",
                where.reason_code,
            )
        if where.q is not None:
            add("(n.awb = {0} OR n.ndr_id = {0})", where.q)
        if after is not None:
            add("(c.updated_at, c.id) < ({}, {})", *after)
        values.append(limit)
        records = await tx.fetch(
            f"{_SELECT} JOIN ndr_event n USING (tenant_ref, ndr_id) WHERE {' AND '.join(clauses)} "
            f"ORDER BY c.updated_at DESC, c.id DESC LIMIT ${len(values)}",
            *values,
        )
        return [_row(r) for r in records]

    async def list_for_contact(self, tx: Tx, tenant_ref: str, phone_hash: bytes) -> list[ConversationRow]:
        """The customer's chat threads, newest first (LLD 10 section 3.5). NEW ones are included."""
        records = await tx.fetch(
            f"{_SELECT} JOIN ndr_event n USING (tenant_ref, ndr_id) "
            "JOIN customer_contact k ON k.id = n.contact_id "
            "WHERE k.tenant_ref = $1 AND k.phone_hash = $2 "
            "ORDER BY coalesce(c.last_message_at, c.created_at) DESC, c.id DESC",
            tenant_ref,
            phone_hash,
        )
        return [_row(r) for r in records]
