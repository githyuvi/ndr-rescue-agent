"""Claims jobs and runs their handlers (LLD 04 section 3.2)."""

import asyncio
import contextlib
import logging
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from app.core.enums import JobKind
from app.core.records import JobRow
from app.jobs.queue import LOCK_S, JobQueue, Requeue
from app.recorder.events import JOB_READY

log = logging.getLogger(__name__)

HANDLER_TIMEOUT_S = 75.0  # below the 90 s job lock
POLL_S = 1.0  # fallback when a NOTIFY is missed
ERROR_BACKOFF_CAP_S = 30.0


@dataclass(frozen=True)
class Lane:
    """Which kinds one slot may claim: ``only`` these (None: any), never those in ``exclude``."""

    name: str
    only: frozenset[JobKind] | None = None
    exclude: frozenset[JobKind] = frozenset()


ANY = Lane("any")
# Kinds that a busy queue must never starve: the first message, the reminders and the handover.
FOLLOW_UP = Lane(
    "follow_up",
    only=frozenset({JobKind.FIRST_CONTACT, JobKind.NDR_CLOSED, JobKind.REMINDER, JobKind.HANDOVER}),
)
# write_retry waits in the TMS rate limiter, so it may hold only some of the slots.
NO_TMS_RETRY = Lane("general", exclude=frozenset({JobKind.WRITE_RETRY}))


def lanes_for(concurrency: int) -> list[Lane]:
    """One follow-up slot, a quarter of the slots open to every kind, the rest every kind but
    write_retry. Below 4 slots every slot takes any kind."""
    if concurrency < 4:
        return [ANY] * concurrency
    open_to_all = max(1, concurrency // 4)
    return [FOLLOW_UP] + [ANY] * open_to_all + [NO_TMS_RETRY] * (concurrency - 1 - open_to_all)


class Handler(Protocol):
    async def __call__(self, job: JobRow) -> None: ...  # returns normally = done


class NoHandler(Exception):
    """A job of a kind that nobody registered. It is retried, then goes dead with an alert."""


class JobRunner:
    def __init__(
        self,
        queue: JobQueue,
        handlers: Mapping[JobKind, Handler],
        *,
        concurrency: int = 8,
        timeout_s: float = HANDLER_TIMEOUT_S,
        poll_s: float = POLL_S,
    ) -> None:
        if timeout_s >= LOCK_S:
            raise ValueError("the handler timeout must be below the job lock")
        self._queue = queue
        self._handlers = handlers
        self._lanes = lanes_for(concurrency)
        self._timeout_s = timeout_s
        self._poll_s = poll_s
        self.worker_id = f"{os.getpid()}-{secrets.token_hex(4)}"
        self._wake = asyncio.Event()

    async def run(self, stop: asyncio.Event) -> None:
        """Returns after ``stop`` is set and the running handlers have finished."""
        listener = await self._queue.db.connect_dedicated()
        try:
            await listener.add_listener(JOB_READY, lambda *_: self._wake.set())
            async with asyncio.TaskGroup() as slots:
                for lane in self._lanes:
                    slots.create_task(self._slot(stop, lane))
                await stop.wait()
                self._wake.set()
        finally:
            await listener.close()

    async def run_one(self, lane: Lane = ANY) -> bool:
        """Claim and run one due job of the lane's kinds. False when there is none."""
        job = await self._queue.claim(self.worker_id, only=lane.only, exclude=lane.exclude)
        if job is None:
            return False
        try:
            handler = self._handlers.get(job.kind)
            if handler is None:
                raise NoHandler()
            await asyncio.wait_for(handler(job), self._timeout_s)
        except Requeue as again:
            await self._queue.requeue(job, again.delay_s)
        except Exception as error:
            await self._queue.fail(job, error)
        else:
            await self._queue.complete(job)
        return True

    async def _slot(self, stop: asyncio.Event, lane: Lane) -> None:
        pause = 1.0
        while not stop.is_set():
            self._wake.clear()  # before the claim, so a NOTIFY during it is not lost
            try:
                ran = await self.run_one(lane)
                pause = 1.0
            except Exception as error:  # the database is away: wait longer each time
                log.error("job.runner_error", extra={"code": type(error).__name__})
                await _wait(stop, pause)
                pause = min(pause * 2, ERROR_BACKOFF_CAP_S)
                continue
            if not ran and not stop.is_set():
                await _wait(self._wake, self._poll_s)


async def _wait(event: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(event.wait(), seconds)
