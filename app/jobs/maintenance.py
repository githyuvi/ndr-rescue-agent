"""Periodic upkeep in the worker (LLD 04 sections 3.5 and 3.7).

Built here: write recovery and job clean-up. Phase 09 passes the other sweeps as ``extra``.
"""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence

from app.core.enums import AlertKind
from app.db.pool import Database
from app.db.repos.jobs import JobRepo
from app.recorder.recorder import Recorder
from app.writeback.executor import WriteBack

log = logging.getLogger(__name__)

INTERVAL_S = 600.0

Sweep = Callable[[], Awaitable[object]]


class Maintenance:
    def __init__(
        self,
        db: Database,
        recorder: Recorder,
        writeback: WriteBack,
        *,
        extra: Sequence[Sweep] = (),
        interval_s: float = INTERVAL_S,
    ) -> None:
        self._db = db
        self._recorder = recorder
        self._jobs = JobRepo()
        self._interval_s = interval_s
        self._sweeps: tuple[Sweep, ...] = (writeback.recover, self._clean_jobs, *extra)

    async def run_once(self) -> None:
        """A failing sweep does not stop the others."""
        for sweep in self._sweeps:
            try:
                await sweep()
            except Exception as error:
                log.error("maintenance.failed", extra={"code": type(error).__name__})

    async def run(self, stop: asyncio.Event) -> None:
        """Once at start-up (recovery), then every ten minutes."""
        while not stop.is_set():
            await self.run_once()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval_s)

    async def _clean_jobs(self) -> None:
        async with self._db.tx() as tx:
            await self._jobs.delete_done(tx)
            if not await self._jobs.died_since(tx, hours=24):
                await self._recorder.clear_alert(tx, AlertKind.JOBS_DEAD)
