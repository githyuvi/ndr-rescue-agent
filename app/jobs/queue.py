"""The PostgreSQL job queue: NOTIFY, backoff and the jobs_dead alert over JobRepo (LLD 04)."""

import logging
import random
from collections.abc import Collection

from app.core.enums import AlertKind
from app.core.records import JobRow, NewJob
from app.db.pool import Database
from app.db.repos.jobs import JobRepo
from app.db.tx import Tx
from app.recorder.events import JobReady
from app.recorder.recorder import Recorder

log = logging.getLogger(__name__)

LOCK_S = 90
BACKOFF_CAP_S = 300.0


class Requeue(Exception):
    """Raised by a handler to run again later without counting an attempt (for example, lease busy)."""

    def __init__(self, delay_s: float) -> None:
        super().__init__(f"requeue in {delay_s} s")
        self.delay_s = delay_s


def job_backoff(attempts: int, rng: random.Random) -> float:
    """About 2^attempts seconds, between half and all of it, never above 300 s."""
    ceiling = min(BACKOFF_CAP_S, 2.0 ** min(attempts, 16))
    return rng.uniform(ceiling / 2, ceiling)


def error_label(error: BaseException) -> str:
    """The class name and code only: an error message can hold customer data."""
    code = getattr(error, "code", None)
    name = type(error).__name__
    return f"{name}:{code}" if isinstance(code, str) else name


class JobQueue:
    def __init__(self, db: Database, recorder: Recorder, *, rng: random.Random | None = None) -> None:
        self.db = db
        self._recorder = recorder
        self._rng = rng or random.Random()
        self._jobs = JobRepo()

    async def enqueue(self, tx: Tx, job: NewJob) -> int | None:
        """None when an active job has the same dedupe_key. Listeners hear of it after the commit."""
        job_id = await self._jobs.insert(tx, job)
        if job_id is not None:
            await self._recorder.notify(tx, JobReady(kind=job.kind))
        return job_id

    async def claim(
        self,
        worker_id: str,
        lock_s: float = LOCK_S,
        *,
        only: Collection[str] | None = None,
        exclude: Collection[str] = (),
    ) -> JobRow | None:
        async with self.db.tx() as tx:
            for dead in await self._jobs.kill_exhausted(tx):
                await self._dead(tx, dead)
            return await self._jobs.claim(tx, worker_id, lock_s, only=only, exclude=exclude)

    async def complete(self, job: JobRow) -> None:
        async with self.db.tx() as tx:
            await self._jobs.complete(tx, job.id, job.locked_by)

    async def fail(self, job: JobRow, error: BaseException) -> None:
        """Retry with backoff, or 'dead' at max_attempts with the jobs_dead alert."""
        label = error_label(error)
        log.warning(
            "job.failed",
            extra={"job_id": job.id, "kind": job.kind.value, "attempt": job.attempts, "code": label},
        )
        async with self.db.tx() as tx:
            row = await self._jobs.fail(
                tx,
                job.id,
                job.locked_by,
                delay_s=job_backoff(job.attempts, self._rng),
                last_error=label,
            )
            if row is not None and row.status == "dead":
                await self._dead(tx, row)

    async def requeue(self, job: JobRow, delay_s: float) -> None:
        async with self.db.tx() as tx:
            await self._jobs.requeue(tx, job.id, job.locked_by, delay_s)

    async def _dead(self, tx: Tx, job: JobRow) -> None:
        await self._recorder.raise_alert(tx, AlertKind.JOBS_DEAD, {"kind": job.kind.value, "job_id": job.id})
