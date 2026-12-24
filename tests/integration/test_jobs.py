"""The job queue and runner against PostgreSQL: claims, crashes, dedupe, backoff, NOTIFY, alerts."""
# ruff: noqa: F401, F811  (fixtures are imported by name from virtual_time)

import asyncio
from collections import Counter
from datetime import timedelta

import pytest

from app.config import Settings
from app.core.enums import JobKind
from app.core.records import NewJob
from app.db.repos.jobs import JobRepo
from app.db.repos.ops import AlertRepo
from app.jobs.queue import JobQueue, Requeue
from app.jobs.runner import JobRunner
from app.recorder.recorder import Recorder

from .virtual_time import clock, db

JOBS = JobRepo()


@pytest.fixture
def queue(db) -> JobQueue:
    return JobQueue(db, Recorder(Settings(_env_file=None)))


def job(clock, kind=JobKind.FIRST_CONTACT, priority=2, sort_s=0, **extra) -> NewJob:
    now = clock.now()
    return NewJob(kind=kind, priority=priority, due_at=now, sort_at=now + timedelta(seconds=sort_s), **extra)


async def enqueue(queue: JobQueue, new: NewJob) -> int | None:
    async with queue.db.tx() as tx:
        return await queue.enqueue(tx, new)


async def stored(queue: JobQueue, job_id: int):
    async with queue.db.tx() as tx:
        return await JOBS.get(tx, job_id)


async def alerts(queue: JobQueue) -> list[str]:
    async with queue.db.tx() as tx:
        return [a["kind"] for a in await AlertRepo().list_active(tx)]


async def test_order_is_priority_then_deadline(queue, clock):
    backlog = await enqueue(queue, job(clock, priority=4, sort_s=-600))
    later = await enqueue(queue, job(clock, sort_s=600))
    sooner = await enqueue(queue, job(clock, sort_s=300))
    claimed = [(await queue.claim("w")).id for _ in range(3)]
    assert claimed == [sooner, later, backlog]
    assert await queue.claim("w") is None


async def test_8_claimers_and_100_jobs_each_runs_once(queue, clock):
    ids = [await enqueue(queue, job(clock)) for _ in range(100)]
    ran: Counter = Counter()
    done = asyncio.Event()
    running = peak = 0

    async def handler(claimed):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.005)
        running -= 1
        ran[claimed.id] += 1
        if sum(ran.values()) == 100:
            done.set()

    stop = asyncio.Event()
    handlers = {JobKind.FIRST_CONTACT: handler}
    runners = [JobRunner(queue, handlers, concurrency=4, poll_s=0.05) for _ in range(2)]
    tasks = [asyncio.create_task(r.run(stop)) for r in runners]
    await asyncio.wait_for(done.wait(), 30)
    stop.set()
    await asyncio.wait_for(asyncio.gather(*tasks), 10)
    assert ran == Counter(ids)
    assert peak > 1
    assert {(await stored(queue, i)).status for i in ids} == {"done"}


async def test_a_notify_wakes_the_runner(queue, clock):
    done = asyncio.Event()

    async def handler(_):
        done.set()

    stop = asyncio.Event()
    runner = JobRunner(queue, {JobKind.FIRST_CONTACT: handler}, concurrency=1, poll_s=60)
    task = asyncio.create_task(runner.run(stop))
    await asyncio.sleep(0.3)  # idle and listening
    await enqueue(queue, job(clock))
    await asyncio.wait_for(done.wait(), 5)
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_a_dead_workers_job_runs_again_and_ends_dead(queue, clock):
    job_id = await enqueue(queue, job(clock, max_attempts=3))
    for attempt in (1, 2, 3):
        claimed = await queue.claim(f"crashing-{attempt}")
        assert (claimed.id, claimed.attempts) == (job_id, attempt)
        assert await queue.claim("other") is None  # still locked
        await clock.sleep(91)
    assert await queue.claim("other") is None
    assert (await stored(queue, job_id)).status == "dead"
    assert await alerts(queue) == ["jobs_dead"]


async def test_dedupe_while_active_only(queue, clock):
    first = await enqueue(queue, job(clock, dedupe_key="first_contact:c1"))
    assert first is not None
    assert await enqueue(queue, job(clock, dedupe_key="first_contact:c1")) is None
    claimed = await queue.claim("w")
    assert await enqueue(queue, job(clock, dedupe_key="first_contact:c1")) is None
    await queue.complete(claimed)
    assert await enqueue(queue, job(clock, dedupe_key="first_contact:c1")) not in (None, first)


async def test_failures_back_off_and_requeue_counts_nothing(queue, clock):
    async def boom(_):
        raise ValueError("9876543210")

    async def busy(_):
        raise Requeue(1)

    handlers = {JobKind.FIRST_CONTACT: boom, JobKind.STOP_PLAN: busy}
    runner = JobRunner(queue, handlers)
    failing = await enqueue(queue, job(clock, max_attempts=2))
    assert await runner.run_one()
    row = await stored(queue, failing)
    assert (row.status, row.attempts, row.last_error) == ("queued", 1, "ValueError")
    assert timedelta(seconds=1) <= row.due_at - clock.now() <= timedelta(seconds=2)
    assert not await runner.run_one()  # not due yet
    await clock.sleep(3)
    assert await runner.run_one()
    assert (await stored(queue, failing)).status == "dead"
    assert await alerts(queue) == ["jobs_dead"]

    waiting = await enqueue(queue, job(clock, kind=JobKind.STOP_PLAN))
    assert await runner.run_one()
    row = await stored(queue, waiting)
    assert (row.status, row.attempts, row.due_at - clock.now()) == ("queued", 0, timedelta(seconds=1))


async def test_a_hung_handler_and_a_missing_one_are_failures(queue, clock):
    async def hang(_):
        await asyncio.Event().wait()

    runner = JobRunner(queue, {JobKind.FIRST_CONTACT: hang}, timeout_s=0.05)
    hung = await enqueue(queue, job(clock))
    unknown = await enqueue(queue, job(clock, kind=JobKind.REMINDER, priority=3))
    assert await runner.run_one() and await runner.run_one()
    assert (await stored(queue, hung)).last_error == "TimeoutError"
    assert (await stored(queue, unknown)).last_error == "NoHandler"
