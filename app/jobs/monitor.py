"""The web process watches the worker's heartbeat and raises ``worker_stale`` (LLD 04 §3.6)."""

import asyncio
import contextlib
import logging

from app.core.clock import Clock
from app.core.enums import AlertKind
from app.db.pool import Database
from app.db.repos.ops import HeartbeatRepo
from app.recorder.recorder import Recorder

log = logging.getLogger(__name__)

INTERVAL_S = 30.0
STALE_AFTER_S = 60.0


class WorkerMonitor:
    def __init__(
        self,
        db: Database,
        recorder: Recorder,
        clock: Clock,
        *,
        interval_s: float = INTERVAL_S,
        stale_after_s: float = STALE_AFTER_S,
    ) -> None:
        self._db = db
        self._recorder = recorder
        self._clock = clock
        self._interval_s = interval_s
        self._stale_after_s = stale_after_s
        self._started = clock.monotonic()
        self._heartbeats = HeartbeatRepo()

    async def check(self) -> None:
        async with self._db.tx() as tx:
            age = await self._heartbeats.age_s(tx, "worker")
            if age is None:  # no worker yet: allow it the same time to appear
                if self._clock.monotonic() - self._started > self._stale_after_s:
                    await self._recorder.raise_alert(tx, AlertKind.WORKER_STALE)
            elif age > self._stale_after_s:
                await self._recorder.raise_alert(tx, AlertKind.WORKER_STALE, {"age_s": int(age)})
            else:
                await self._recorder.clear_alert(tx, AlertKind.WORKER_STALE)

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.check()
            except Exception as error:
                log.error("monitor.failed", extra={"code": type(error).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval_s)
