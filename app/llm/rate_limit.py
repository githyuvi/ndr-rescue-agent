"""A requests-per-minute limit shared by every caller of one client (LLD 06 §3.5).

It runs on real time on purpose. The provider counts real minutes, so a test clock or the harness's
virtual clock must not move it. Tests inject ``monotonic`` and ``sleep`` instead.
"""

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable

WINDOW_S = 60.0


class RateLimited(Exception):
    """The next free slot is later than the caller can wait."""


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
        self._per_minute, self._monotonic, self._sleep = per_minute, monotonic, sleep
        self._slots: deque[float] = deque(maxlen=per_minute)  # start times, the latest last

    async def acquire(self, max_wait_s: float) -> None:
        """Wait for a slot. Raises RateLimited at once, taking no slot, if it is over ``max_wait_s`` away."""
        now = self._monotonic()
        # No more than per_minute starts in any 60 s: the next is a minute after the oldest of the last few.
        at = now if len(self._slots) < self._per_minute else max(now, self._slots[0] + WINDOW_S)
        if at - now > max_wait_s:
            raise RateLimited
        self._slots.append(at)  # taken before waiting, so that callers queue in order
        if at > now:
            await self._sleep(at - now)
