"""The web process: ``python -m app.web``.

It runs exactly one uvicorn worker: the rate limit of a grader's TMS key is counted in this
process's memory (T18). The keys are also stored encrypted, so they survive a restart.
"""

import asyncio
import contextlib
import logging
import sys
from dataclasses import dataclass

import uvicorn
from fastapi import FastAPI

from app.api.app import create_app
from app.api.auth import OpsAuth, auth_router
from app.api.brands import brands_router
from app.api.chat import chat_router
from app.api.console import console_router
from app.api.eval import EvalService
from app.api.metrics import metrics_router
from app.api.sse import SseHubs, close_on_exit, stream_router
from app.api.tms_webhook import tms_webhook_router
from app.channels.inbound import InboundRouter
from app.channels.registry import build_registry
from app.config import Settings, load_settings
from app.conversation.turn_service import TurnService
from app.core.clock import Clock, SystemClock
from app.core.crypto import Crypto
from app.core.errors import AppError
from app.core.logging import configure_logging
from app.db.pool import Database
from app.db.repos.contacts import ContactRepo
from app.db.repos.eval_keys import EvalKeyRepo
from app.domain.brands import BrandService
from app.jobs.heartbeat import Heartbeat
from app.jobs.monitor import WorkerMonitor
from app.jobs.queue import JobQueue
from app.outbound.composer import ReplyComposer
from app.outbound.gate import OutboundGate
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory, make_http_client, recorder_alerts
from app.tms.eval_keys import EvalKeyStore
from app.understanding.gateway import LlmGateway, LlmProvider, build_provider
from app.understanding.rules import Lexicons, Rules
from app.writeback.executor import WriteBack

log = logging.getLogger(__name__)

KEY_SWEEP_S = 3600.0


@dataclass(frozen=True)
class WebProcess:
    app: FastAPI
    turns: TurnService
    eval_keys: EvalKeyStore
    hubs: SseHubs
    monitor: WorkerMonitor
    heartbeat: Heartbeat


def build(
    settings: Settings, db: Database, http, clock: Clock, provider: LlmProvider
) -> WebProcess:
    """Wires the services. ``http`` comes from make_http_client. A missing file or key raises here."""
    crypto = Crypto(settings.require("pii_encryption_key"))
    recorder = Recorder()
    queue = JobQueue(db, recorder)
    eval_keys = EvalKeyStore(crypto, clock, settings.rate_ceilings)
    tms = TmsClientFactory(
        settings, http, db, clock, eval_keys, alerts=recorder_alerts(db, recorder)
    )
    rules = Rules(Lexicons.load())
    brands = BrandService(db, recorder, clock)
    # The console sends through the same gate as the agent, so no message skips its checks.
    gate = OutboundGate(db, build_registry(settings, recorder), recorder, queue, clock)
    turns = TurnService(
        db=db,
        settings=settings,
        clock=clock,
        crypto=crypto,
        recorder=recorder,
        queue=queue,
        gate=gate,
        writeback=WriteBack(db, tms, queue, recorder, crypto, clock),
        brands=brands,
        tms=tms,
        gateway=LlmGateway(provider, recorder, db, clock, settings),
        rules=rules,
        composer=ReplyComposer(),
    )
    inbound = InboundRouter(db, recorder, queue, clock, ContactRepo(crypto), rules)
    service = None
    if settings.eval_hooks_enabled:
        service = EvalService(
            db=db,
            settings=settings,
            clock=clock,
            crypto=crypto,
            recorder=recorder,
            eval_keys=eval_keys,
            tms=tms,
            brands=brands,
            turns=turns,
            inbound=inbound,
            rules=rules,
        )
    app = create_app(
        db,
        eval_service=service,
        frontend_dist=settings.frontend_dist,
        api_docs=settings.app_env == "development",
    )
    auth = OpsAuth(db, clock)
    hubs = SseHubs(db)
    for router in (
        auth_router(auth),
        console_router(
            db=db, clock=clock, crypto=crypto, recorder=recorder, turns=turns, gate=gate, auth=auth
        ),
        brands_router(db=db, brands=brands, auth=auth),
        chat_router(db, settings, crypto, clock, inbound, hubs),
        stream_router(hubs, auth.require_ops),
        metrics_router(db, clock, auth.require_ops),
        tms_webhook_router(db, recorder),
    ):
        app.include_router(router)
    monitor = WorkerMonitor(db, recorder, clock)
    return WebProcess(app, turns, eval_keys, hubs, monitor, Heartbeat(db, clock))


async def _sweep_keys(keys: EvalKeyStore, db: Database, clock: Clock) -> None:
    while True:
        await asyncio.sleep(KEY_SWEEP_S)
        keys.sweep_idle(clock.now())
        try:
            async with db.tx() as tx:
                await EvalKeyRepo().delete_expired(tx, clock.now())
        except Exception as error:  # the database is away: the next round deletes them
            log.warning("eval_keys.sweep_failed", extra={"code": type(error).__name__})


async def serve(settings: Settings) -> None:
    clock = SystemClock()
    provider = build_provider(settings)
    base_url = settings.require("tms_base_url")
    db = await Database.connect(settings.require("database_url"))
    try:
        async with make_http_client(base_url) as http:
            web = build(settings, db, http, clock, provider)
            server = uvicorn.Server(
                uvicorn.Config(
                    web.app,
                    host=settings.web_host,
                    port=settings.web_port,
                    log_config=None,  # our JSON handler
                    access_log=False,
                )
            )
            close_on_exit(server, web.hubs)  # open streams would otherwise hold up shutdown
            stop = asyncio.Event()
            tasks = [
                asyncio.create_task(_sweep_keys(web.eval_keys, db, clock)),
                asyncio.create_task(web.heartbeat.run("web", stop)),
                asyncio.create_task(web.monitor.run(stop)),
            ]
            try:
                async with web.hubs:
                    await server.serve()
            finally:
                stop.set()
                for task in tasks:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
    finally:
        await db.close()


def main() -> None:
    configure_logging("web")
    try:
        asyncio.run(serve(load_settings()))
    except AppError as error:
        sys.exit(f"error: {error.message}")


if __name__ == "__main__":
    main()
