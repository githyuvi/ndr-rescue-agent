"""The rate limiter: at most one minute's quota per key, with room reserved by priority (LLD 02 section 3).

A class is admitted while the total used in this clock minute is below its ceiling, and the key is
not blocked by a ``Retry-After``. ``PgRateLimiter`` keeps the state in PostgreSQL, so every process
shares it; ``MemoryRateLimiter`` keeps it in this process (grader keys).
"""

import asyncio
import random
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import Priority
from app.db.pool import Database
from app.db.repos.ops import RateRepo
from app.tms.models import KeyRef

JITTER_S = 0.25  # spreads processes over the minute boundary


@dataclass(frozen=True)
class Admitted:
    window_start: datetime
    used: int


@dataclass(frozen=True)
class WaitUntil:
    at: datetime
    reason: Literal["ceiling", "blocked"]


@dataclass(frozen=True)
class DeadlineExceeded:
    would_wait_s: float


AdmitResult = Admitted | WaitUntil | DeadlineExceeded


class RateLimiter(Protocol):
    async def admit(self, key: KeyRef, cls: Priority, deadline: Deadline) -> Admitted | DeadlineExceeded:
        """Waits until a slot is free, or until the deadline would be passed."""
        ...

    async def block(self, key: KeyRef, retry_after_s: float) -> None:
        """Records a 429's Retry-After. It only ever moves the block later."""
        ...


def _minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _wait_until(now: datetime, used: int, ceiling: int, blocked_until: datetime | None) -> WaitUntil:
    """When to try again. A key that is only blocked resumes at ``blocked_until``; a full window
    also has to reach the next minute."""
    boundary = _minute(now) + timedelta(minutes=1)
    if blocked_until is not None and blocked_until > now and (used < ceiling or blocked_until > boundary):
        return WaitUntil(blocked_until, "blocked")
    return WaitUntil(boundary, "ceiling")


class _LoopingLimiter:
    """The admit loop shared by both limiters (LLD 02 section 3.2)."""

    def __init__(self, clock: Clock, ceilings: Mapping[Priority, int], rng: random.Random | None) -> None:
        self._clock = clock
        self._ceilings = dict(ceilings)
        self._rng = rng or random.Random()

    async def _try(self, key: KeyRef, cls: Priority) -> tuple[Admitted | WaitUntil, datetime]:
        """One claim, and the time on the clock that owns the window."""
        raise NotImplementedError

    async def admit(self, key: KeyRef, cls: Priority, deadline: Deadline) -> Admitted | DeadlineExceeded:
        while True:
            result, now = await self._try(key, cls)
            if isinstance(result, Admitted):
                return result
            wait = max(0.0, (result.at - now).total_seconds()) + self._rng.uniform(0, JITTER_S)
            if not deadline.fits(wait):
                return DeadlineExceeded(wait)
            await self._clock.sleep(wait)


class PgRateLimiter(_LoopingLimiter):
    """Our own key. The window uses the database clock, so processes agree on it."""

    def __init__(
        self,
        db: Database,
        clock: Clock,
        ceilings: Mapping[Priority, int],
        *,
        repo: RateRepo | None = None,
        rng: random.Random | None = None,
    ) -> None:
        super().__init__(clock, ceilings, rng)
        self._db = db
        self._repo = repo or RateRepo()

    async def _try(self, key: KeyRef, cls: Priority) -> tuple[Admitted | WaitUntil, datetime]:
        ceiling = self._ceilings[cls]
        async with self._db.tx() as tx:  # short: the window row stays locked until the commit
            claim = await self._repo.try_admit(tx, key.label, int(cls), ceiling)
        if claim.admitted:
            return Admitted(claim.window_start, claim.used), claim.now
        return _wait_until(claim.now, claim.used, ceiling, claim.blocked_until), claim.now

    async def block(self, key: KeyRef, retry_after_s: float) -> None:
        async with self._db.tx() as tx:
            await self._repo.block(tx, key.label, retry_after_s)


class MemoryRateLimiter(_LoopingLimiter):
    """One grader key, in the web process only."""

    def __init__(
        self, clock: Clock, ceilings: Mapping[Priority, int], *, rng: random.Random | None = None
    ) -> None:
        super().__init__(clock, ceilings, rng)
        self._lock = asyncio.Lock()
        self._windows: dict[str, tuple[datetime, int]] = {}
        self._blocked: dict[str, datetime] = {}

    async def _try(self, key: KeyRef, cls: Priority) -> tuple[Admitted | WaitUntil, datetime]:
        ceiling = self._ceilings[cls]
        async with self._lock:
            now = self._clock.now()
            window = _minute(now)
            start, used = self._windows.get(key.label, (window, 0))
            if start != window:
                used = 0
            blocked_until = self._blocked.get(key.label)
            if used < ceiling and (blocked_until is None or blocked_until <= now):
                self._windows[key.label] = (window, used + 1)
                return Admitted(window, used + 1), now
            return _wait_until(now, used, ceiling, blocked_until), now

    async def block(self, key: KeyRef, retry_after_s: float) -> None:
        async with self._lock:
            until = self._clock.now() + timedelta(seconds=retry_after_s)
            current = self._blocked.get(key.label)
            self._blocked[key.label] = until if current is None else max(current, until)
