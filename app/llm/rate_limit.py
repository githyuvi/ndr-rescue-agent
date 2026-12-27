"""A requests-per-minute limit shared by every caller of one client (LLD 06 §3.5).

Calls start evenly spaced: one every ``60 / per_minute`` seconds, with no burst. A provider can read
"60 a minute" as 60 in any rolling minute or as a smaller allowance per second; even spacing keeps both.
(A sliding window of 60 starts in 60 s would let a burst of 60 go at once, then refuse everything for
nearly a minute, longer than a call can wait.) It runs on real time on purpose. The provider counts
real minutes, so a test clock or the harness's virtual clock must not move it. Tests inject
``monotonic`` and ``sleep`` instead.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable

WINDOW_S = 60.0


class RateLimited(Exception):
    """The next free start is later than the caller can wait."""


class RateLimiter:
    def __init__(
        self,
        per_minute: int,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if per_minute < 1:
            raise ValueError("a rate limit needs at least one request a minute")
        self.interval_s = WINDOW_S / per_minute
        self._monotonic, self._sleep = monotonic, sleep
        self._next_free: float | None = None  # the earliest start of the next call

    async def acquire(self, max_wait_s: float) -> None:
        """Wait for the next start. Raises RateLimited, taking no slot, if it is over ``max_wait_s``."""
        now = self._monotonic()
        at = now if self._next_free is None else max(now, self._next_free)
        if at - now > max_wait_s:
            raise RateLimited
        self._next_free = at + self.interval_s  # taken before waiting, so that callers queue in order
        if at > now:
            await self._sleep(at - now)
