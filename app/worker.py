"""The worker process: ``python -m app.worker``.

Job runner, poller, heartbeat and maintenance. It never holds a grader's TMS key. Without
TMS_API_KEY it still runs the queued jobs, but nothing is ingested.
"""

import asyncio
import logging
import signal
import sys
from dataclasses import dataclass

from app.channels.registry import build_registry
from app.config import Settings, load_settings
from app.conversation.turn_service import TurnService
from app.core.clock import Clock, SystemClock
from app.core.crypto import Crypto
from app.core.enums import JobKind
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.db.pool import Database
from app.domain.brands import BrandService
from app.ingestion.poller import Poller
from app.ingestion.store import FeedStore
from app.ingestion.upsert import NdrUpserter
from app.jobs.handlers import (
    register_conversation_handlers,
    register_send_handler,
    register_write_handlers,
    stale_send_sweep,
)
from app.jobs.heartbeat import Heartbeat
from app.jobs.maintenance import Maintenance, housekeeping_sweep
from app.jobs.queue import JobQueue
from app.jobs.runner import Handler, JobRunner
from app.outbound.composer import ReplyComposer
from app.outbound.gate import OutboundGate
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory, make_http_client, recorder_alerts
from app.understanding.gateway import LlmGateway, LlmProvider, build_provider
from app.understanding.rules import Lexicons, Rules
from app.writeback.executor import WriteBack

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerProcess:
    turns: TurnService
    brands: BrandService
    runner: JobRunner
    maintenance: Maintenance
    heartbeat: Heartbeat
    poller: Poller | None  # None without TMS_API_KEY


def build(
    settings: Settings, db: Database, http, clock: Clock, provider: LlmProvider
) -> WorkerProcess:
    """Wires the services. ``http`` comes from make_http_client."""
    crypto = Crypto(settings.require("pii_encryption_key"))
    recorder = Recorder()
    queue = JobQueue(db, recorder)
    tms = TmsClientFactory(settings, http, db, clock, None, alerts=recorder_alerts(db, recorder))
    brands = BrandService(db, recorder, clock)
    gate = OutboundGate(db, build_registry(settings, recorder), recorder, queue, clock)
    writeback = WriteBack(db, tms, queue, recorder, crypto, clock)
    turns = TurnService(
        db=db,
        settings=settings,
        clock=clock,
        crypto=crypto,
        recorder=recorder,
        queue=queue,
        gate=gate,
        writeback=writeback,
        brands=brands,
        tms=tms,
        gateway=LlmGateway(provider, recorder, db, clock, settings),
        rules=Rules(Lexicons.load()),
        composer=ReplyComposer(),
    )
    handlers: dict[JobKind, Handler] = {}
    register_write_handlers(handlers, db=db, writeback=writeback, listener=turns)
    register_send_handler(handlers, gate=gate)
    register_conversation_handlers(handlers, turns=turns, clock=clock)
    maintenance = Maintenance(
        db,
        recorder,
        writeback,
        extra=(stale_send_sweep(db, queue, clock, recorder=recorder), housekeeping_sweep(db, clock)),
    )
    poller = None
    if settings.tms_api_key is not None:
        upserter = NdrUpserter(
            crypto=crypto,
            recorder=recorder,
            queue=queue,
            clock=clock,
            brands=brands,
            settings=settings,
        )
        own = tms.own()
        store = FeedStore(
            db, upserter, crypto, recorder, own.key.tenant_ref, settings.sweep_target_cycle
        )
        poller = Poller(db, own, store, recorder, clock, settings)
    return WorkerProcess(
        turns,
        brands,
        JobRunner(queue, handlers, concurrency=settings.worker_concurrency),
        maintenance,
        Heartbeat(db, clock),
        poller,
    )


async def run(worker: WorkerProcess, db: Database, stop: asyncio.Event) -> None:
    """Returns after ``stop`` is set. A part that crashes takes the process down."""
    listener = await db.connect_dedicated()
    try:
        await worker.brands.listen(listener)
        async with asyncio.TaskGroup() as parts:
            parts.create_task(worker.heartbeat.run("worker", stop))
            parts.create_task(worker.runner.run(stop))
            parts.create_task(worker.maintenance.run(stop))
            if worker.poller is not None:
                parts.create_task(worker.poller.run(stop))
            else:
                log.warning("worker.ingestion_off", extra={"code": "TMS_API_KEY_NOT_SET"})
    finally:
        await listener.close()


async def serve(settings: Settings) -> None:
    clock = SystemClock()
    provider = build_provider(settings)
    base_url = settings.require("tms_base_url")
    db = await Database.connect(settings.require("database_url"))
    try:
        async with make_http_client(base_url) as http:
            stop = asyncio.Event()
            for number in (signal.SIGINT, signal.SIGTERM):
                asyncio.get_running_loop().add_signal_handler(number, stop.set)
            await run(build(settings, db, http, clock, provider), db, stop)
    finally:
        await db.close()


def main() -> None:
    configure_logging("worker")
    try:
        asyncio.run(serve(load_settings()))
    except AppError as error:
        sys.exit(f"error: {error.message}")


if __name__ == "__main__":
    main()
