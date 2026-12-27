"""The job queue table (LLD 04). JobQueue adds NOTIFY, backoff and alerts on top."""

from collections.abc import Collection
from typing import Any

from app.core.records import JobRow, NewJob
from app.db.tx import Tx, affected


def _row(record: Any) -> JobRow | None:
    return None if record is None else JobRow.model_validate(dict(record))


class JobRepo:
    async def insert(self, tx: Tx, job: NewJob) -> int | None:
        """None when an active job has the same dedupe_key."""
        return await tx.fetchval(
            "INSERT INTO job (kind, conversation_id, write_id, message_id, priority, sort_at, due_at, "
            "dedupe_key, max_attempts) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) "
            "ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued','running') "
            "DO NOTHING RETURNING id",
            job.kind,
            job.conversation_id,
            job.write_id,
            job.message_id,
            job.priority,
            job.sort_at or job.due_at,
            job.due_at,
            job.dedupe_key,
            job.max_attempts,
        )

    async def get(self, tx: Tx, job_id: int) -> JobRow | None:
        return _row(await tx.fetchrow("SELECT * FROM job WHERE id = $1", job_id))

    async def claim(
        self,
        tx: Tx,
        worker_id: str,
        lock_s: float = 90,
        *,
        only: Collection[str] | None = None,
        exclude: Collection[str] = (),
    ) -> JobRow | None:
        """The next due job, or one whose worker died. ``attempts`` already counts this run.

        ``only`` and ``exclude`` limit the kinds, for a runner slot's lane (LLD 04 §3.2)."""
        return _row(
            await tx.fetchrow(
                "UPDATE job SET status = 'running', locked_by = $1, attempts = attempts + 1, "
                "locked_until = now() + make_interval(secs => $2) WHERE id = ("
                "SELECT id FROM job WHERE ((status = 'queued' AND due_at <= now()) "
                "OR (status = 'running' AND locked_until < now() AND attempts < max_attempts)) "
                "AND ($3::text[] IS NULL OR kind = ANY($3::text[])) AND NOT (kind = ANY($4::text[])) "
                "ORDER BY priority, sort_at, id FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *",
                worker_id,
                float(lock_s),
                None if only is None else sorted(only),
                sorted(exclude),
            )
        )

    async def backlog(self, tx: Tx, waited_s: float) -> dict[str, tuple[int, float]]:
        """Queued jobs due more than ``waited_s`` ago: kind -> (count, oldest wait in seconds)."""
        rows = await tx.fetch(
            "SELECT kind, count(*) AS n, extract(epoch FROM now() - min(due_at)) AS oldest_s FROM job "
            "WHERE status = 'queued' AND due_at <= now() - make_interval(secs => $1) GROUP BY kind",
            float(waited_s),
        )
        return {r["kind"]: (int(r["n"]), float(r["oldest_s"])) for r in rows}

    async def kill_exhausted(self, tx: Tx) -> list[JobRow]:
        """Jobs that used every attempt and still lost their worker become 'dead'."""
        records = await tx.fetch(
            "UPDATE job SET status = 'dead', finished_at = now(), locked_by = NULL, locked_until = NULL "
            "WHERE status = 'running' AND locked_until < now() AND attempts >= max_attempts RETURNING *"
        )
        return [_row(r) for r in records]

    async def complete(self, tx: Tx, job_id: int, worker_id: str) -> bool:
        """False when the job is no longer this worker's."""
        tag = await tx.execute(
            "UPDATE job SET status = 'done', finished_at = now(), locked_by = NULL, locked_until = NULL "
            "WHERE id = $1 AND locked_by = $2 AND status = 'running'",
            job_id,
            worker_id,
        )
        return affected(tag) == 1

    async def fail(
        self, tx: Tx, job_id: int, worker_id: str, *, delay_s: float, last_error: str
    ) -> JobRow | None:
        """Queued again after ``delay_s``, or 'dead' at max_attempts. last_error: class and code only."""
        return _row(
            await tx.fetchrow(
                "UPDATE job SET status = CASE WHEN attempts >= max_attempts THEN 'dead' ELSE 'queued' END, "
                "finished_at = CASE WHEN attempts >= max_attempts THEN now() END, "
                "due_at = now() + make_interval(secs => $3), last_error = $4, "
                "locked_by = NULL, locked_until = NULL "
                "WHERE id = $1 AND locked_by = $2 AND status = 'running' RETURNING *",
                job_id,
                worker_id,
                float(delay_s),
                last_error,
            )
        )

    async def requeue(self, tx: Tx, job_id: int, worker_id: str, delay_s: float) -> bool:
        """Run again later without counting this attempt."""
        tag = await tx.execute(
            "UPDATE job SET status = 'queued', attempts = greatest(attempts - 1, 0), "
            "due_at = now() + make_interval(secs => $3), locked_by = NULL, locked_until = NULL "
            "WHERE id = $1 AND locked_by = $2 AND status = 'running'",
            job_id,
            worker_id,
            float(delay_s),
        )
        return affected(tag) == 1

    async def delete_done(self, tx: Tx, older_than_days: int = 7) -> int:
        tag = await tx.execute(
            "DELETE FROM job WHERE status = 'done' AND finished_at < now() - make_interval(days => $1)",
            older_than_days,
        )
        return affected(tag)

    async def died_since(self, tx: Tx, hours: int = 24) -> int:
        return await tx.fetchval(
            "SELECT count(*) FROM job WHERE status = 'dead' "
            "AND finished_at > now() - make_interval(hours => $1)",
            hours,
        )

    async def count_dead(self, tx: Tx, dedupe_key: str) -> int:
        """Dead jobs are kept, so this counts every round that gave up."""
        return await tx.fetchval(
            "SELECT count(*) FROM job WHERE dedupe_key = $1 AND status = 'dead'", dedupe_key
        )
