"""The web process: ``python -m app.web``.

It runs exactly one uvicorn worker, because the graders' TMS keys live in this process's memory (T18).
"""

import asyncio
import contextlib
import logging
import sys
from dataclasses import dataclass

import uvicorn
from fastapi import FastAPI

from app.api.app import create_app
from app.api.eval import EvalService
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
from app.domain.brands import BrandService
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


def build(
    settings: Settings, db: Database, http, clock: Clock, provider: LlmProvider
) -> WebProcess:
    """Wires the services. ``http`` comes from make_http_client. A missing file or key raises here."""
    crypto = Crypto(settings.require("pii_encryption_key"))
    recorder = Recorder(settings)
    queue = JobQueue(db, recorder)
    eval_keys = EvalKeyStore(crypto, clock, settings.rate_ceilings)
    tms = TmsClientFactory(
        settings, http, db, clock, eval_keys, alerts=recorder_alerts(db, recorder)
    )
    rules = Rules(Lexicons.load())
    brands = BrandService(db, recorder, clock)
    turns = TurnService(
        db=db,
        settings=settings,
        clock=clock,
        crypto=crypto,
        recorder=recorder,
        queue=queue,
        gate=OutboundGate(db, build_registry(settings, recorder), recorder, queue, clock),
        writeback=WriteBack(db, tms, queue, recorder, crypto, clock),
        brands=brands,
        tms=tms,
        gateway=LlmGateway(provider, recorder, db, clock, settings),
        rules=rules,
        composer=ReplyComposer(),
    )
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
            inbound=InboundRouter(db, recorder, queue, clock, ContactRepo(crypto), rules),
            rules=rules,
        )
    return WebProcess(create_app(db, eval_service=service), turns, eval_keys)


async def _sweep_keys(keys: EvalKeyStore, clock: Clock) -> None:
    while True:
        await asyncio.sleep(KEY_SWEEP_S)
        keys.sweep_idle(clock.now())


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
            sweeper = asyncio.create_task(_sweep_keys(web.eval_keys, clock))
            try:
                await server.serve()
            finally:
                sweeper.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await sweeper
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
