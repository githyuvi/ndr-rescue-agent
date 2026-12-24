"""Each process says it is alive every 15 s (LLD 04 §3.6)."""

import asyncio
import contextlib
import logging
import os
import socket
from typing import Literal

from app.core.clock import Clock
from app.db.pool import Database
from app.db.repos.ops import HeartbeatRepo

log = logging.getLogger(__name__)

INTERVAL_S = 15.0


class Heartbeat:
    def __init__(self, db: Database, clock: Clock, *, interval_s: float = INTERVAL_S) -> None:
        self._db = db
        self._clock = clock
        self._interval_s = interval_s
        self._repo = HeartbeatRepo()

    async def beat(self, role: Literal["web", "worker"], started_at) -> None:
        async with self._db.tx() as tx:
            name = f"{role}:{socket.gethostname()}:{os.getpid()}"
            await self._repo.beat(tx, name, role, started_at)

    async def run(self, role: Literal["web", "worker"], stop: asyncio.Event) -> None:
        started_at = self._clock.now()
        while not stop.is_set():
            try:
                await self.beat(role, started_at)
            except Exception as error:
                log.error("heartbeat.failed", extra={"code": type(error).__name__})
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self._interval_s)
