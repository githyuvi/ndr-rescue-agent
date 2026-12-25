"""Rate limiter windows, pincode cache, alerts and process heartbeats (LLD 02 §3.1, 04, 07 §3.3)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from app.db.tx import Tx, affected


@dataclass(frozen=True)
class RateClaim:
    """All times are the database clock, so that processes agree."""

    admitted: bool
    used: int
    window_start: datetime
    now: datetime
    blocked_until: datetime | None

    @property
    def retry_at(self) -> datetime:
        """When not admitted: the next minute, or later if the key is blocked."""
        boundary = self.window_start + timedelta(minutes=1)
        return max(boundary, self.blocked_until) if self.blocked_until else boundary


class RateRepo:
    async def try_admit(self, tx: Tx, key_label: str, priority: int, ceiling: int) -> RateClaim:
        """Claim one slot of this minute if the total used is below ``ceiling`` and the key is not blocked.

        Use a transaction of its own and commit at once: the window row stays locked until then.
        """
        await tx.execute(
            "INSERT INTO rate_key (key_label) VALUES ($1) ON CONFLICT DO NOTHING", key_label
        )
        await tx.execute(
            "INSERT INTO rate_window (key_label, window_start) VALUES ($1, date_trunc('minute', now())) "
            "ON CONFLICT DO NOTHING",
            key_label,
        )
        claimed = await tx.fetchval(
            "UPDATE rate_window w SET used = used + 1, "
            "used_by_class[$2 + 1] = used_by_class[$2 + 1] + 1 "
            "WHERE w.key_label = $1 AND w.window_start = date_trunc('minute', now()) AND w.used < $3 "
            "AND NOT EXISTS (SELECT 1 FROM rate_key k WHERE k.key_label = $1 AND k.blocked_until > now()) "
            "RETURNING used",
            key_label,
            int(priority),
            ceiling,
        )
        row = await tx.fetchrow(
            "SELECT now() AS now, w.window_start, w.used, k.blocked_until FROM rate_window w "
            "JOIN rate_key k USING (key_label) "
            "WHERE w.key_label = $1 AND w.window_start = date_trunc('minute', now())",
            key_label,
        )
        return RateClaim(
            admitted=claimed is not None,
            used=claimed if claimed is not None else row["used"],
            window_start=row["window_start"],
            now=row["now"],
            blocked_until=row["blocked_until"],
        )

    async def block(self, tx: Tx, key_label: str, seconds: float) -> None:
        """Shared Retry-After. It only ever moves later."""
        await tx.execute(
            "INSERT INTO rate_key (key_label, blocked_until) "
            "VALUES ($1, now() + make_interval(secs => $2)) "
            "ON CONFLICT (key_label) DO UPDATE SET "
            "blocked_until = greatest(rate_key.blocked_until, excluded.blocked_until)",
            key_label,
            float(seconds),
        )

    async def prune(self, tx: Tx, older_than_days: int = 1) -> int:
        return affected(
            await tx.execute(
                "DELETE FROM rate_window WHERE window_start < now() - make_interval(days => $1)",
                older_than_days,
            )
        )


@dataclass(frozen=True)
class PincodeHit:
    pincode: str
    valid: bool
    serviceable: bool


class PincodeCacheRepo:
    """Keyed by TMS tenant and pincode: one tenant's answer is never used for another."""

    async def get(
        self, tx: Tx, tenant_ref: str, pincode: str, max_age: timedelta = timedelta(hours=24)
    ) -> PincodeHit | None:
        record = await tx.fetchrow(
            "SELECT pincode, valid, serviceable FROM pincode_cache "
            "WHERE tenant_ref = $1 AND pincode = $2 AND checked_at > now() - $3::interval",
            tenant_ref,
            pincode,
            max_age,
        )
        return None if record is None else PincodeHit(**dict(record))

    async def put(self, tx: Tx, tenant_ref: str, pincode: str, valid: bool, serviceable: bool) -> None:
        await tx.execute(
            "INSERT INTO pincode_cache (tenant_ref, pincode, valid, serviceable, checked_at) "
            "VALUES ($1,$2,$3,$4, now()) ON CONFLICT (tenant_ref, pincode) "
            "DO UPDATE SET valid = $3, serviceable = $4, checked_at = now()",
            tenant_ref,
            pincode,
            valid,
            serviceable,
        )

    async def prune(self, tx: Tx, older_than_hours: int = 24) -> int:
        return affected(
            await tx.execute(
                "DELETE FROM pincode_cache WHERE checked_at < now() - make_interval(hours => $1)",
                older_than_hours,
            )
        )


class AlertRepo:
    """The writes go through the Recorder, which also notifies."""

    async def raise_(self, tx: Tx, kind: str, detail: dict[str, Any]) -> bool:
        """True when the alert was not active before."""
        was_active = await tx.fetchval(
            "SELECT cleared_at IS NULL FROM alert WHERE kind = $1 FOR UPDATE", kind
        )
        await tx.execute(
            "INSERT INTO alert (kind, raised_at, detail) VALUES ($1, now(), $2) "
            "ON CONFLICT (kind) DO UPDATE SET detail = excluded.detail, cleared_at = NULL, "
            "raised_at = CASE WHEN alert.cleared_at IS NULL THEN alert.raised_at ELSE now() END",
            kind,
            detail,
        )
        return not was_active

    async def clear(self, tx: Tx, kind: str) -> bool:
        """True when it was active."""
        tag = await tx.execute(
            "UPDATE alert SET cleared_at = now() WHERE kind = $1 AND cleared_at IS NULL", kind
        )
        return affected(tag) == 1

    async def list_active(self, tx: Tx) -> list[dict[str, Any]]:
        """``{kind, since, detail}``, oldest first."""
        records = await tx.fetch(
            "SELECT kind, raised_at AS since, detail FROM alert WHERE cleared_at IS NULL ORDER BY raised_at"
        )
        return [dict(r) for r in records]


class HeartbeatRepo:
    async def beat(
        self, tx: Tx, process: str, role: str, started_at: datetime, version: str | None = None
    ) -> None:
        await tx.execute(
            "INSERT INTO process_heartbeat (process, role, started_at, last_seen, version) "
            "VALUES ($1,$2,$3, now(), $4) ON CONFLICT (process) DO UPDATE SET last_seen = now()",
            process,
            role,
            started_at,
            version,
        )

    async def age_s(self, tx: Tx, role: str) -> float | None:
        """Seconds since the newest heartbeat of this role. None when there is none."""
        value = await tx.fetchval(
            "SELECT extract(epoch FROM now() - max(last_seen))::float8 FROM process_heartbeat "
            "WHERE role = $1",
            role,
        )
        return value
