"""Replays gold conversations through the real application: the eval HTTP API of app.web, the job
runner of app.worker for the timers, real PostgreSQL in a database made and dropped here, and the
integration suite's fake TMS. The real TMS is never called.
"""

import asyncio
import base64
import os
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
from pydantic import SecretStr

from app import web as web_process
from app import worker as worker_process
from app.config import Settings
from app.db.migrate import migrate
from app.db.pool import Database, connect_dedicated
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo
from app.domain.brands import seed_brands
from app.tms.client import make_http_client
from tests.integration.fake_tms import FakeTms  # the only thing taken from the test suites

from .clock import START, VirtualClock
from .scoring import TIMER_POINTS, Message, Run, Step

ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://ndr@localhost:5433/postgres")
PROBE = "hello?"


@dataclass(frozen=True)
class Usage:
    calls: int
    priced: int
    input_tokens: int
    output_tokens: int
    cache_hit_tokens: int
    cost_usd_low: float
    cost_usd_high: float
    latency_ms: int


async def _admin(sql: str) -> None:
    connection = await asyncpg.connect(ADMIN_URL, timeout=5)
    try:
        await connection.execute(sql)
    finally:
        await connection.close()


@asynccontextmanager
async def stack(provider, *, start: datetime = START, own_key: str | None = None):
    """A migrated throwaway database, the fake TMS, and the web and worker processes wired to both.
    With ``own_key`` the worker also polls the feed of that tenant."""
    if urlsplit(ADMIN_URL).hostname not in ("localhost", "127.0.0.1"):
        raise SystemExit("error: the harness only creates databases on a local server")
    name = f"ndr_eval_harness_{secrets.token_hex(6)}"
    await _admin(f'CREATE DATABASE "{name}"')
    try:
        url = urlunsplit(urlsplit(ADMIN_URL)._replace(path=f"/{name}"))
        connection = await connect_dedicated(url)
        try:
            await migrate(connection)
        finally:
            await connection.close()
        clock = await VirtualClock.install(url, start)
        db = await Database.connect(url)
        fake = FakeTms(clock)
        await fake.start()
        try:
            await seed_brands(db)
            settings = Settings(
                tms_base_url=fake.url,
                tms_api_key=SecretStr(own_key) if own_key else None,
                database_url=SecretStr(url),
                pii_encryption_key=SecretStr(base64.b64encode(secrets.token_bytes(32)).decode()),
                eval_hooks_enabled=True,
                _env_file=None,
            )
            async with make_http_client(fake.url) as tms_http:
                web = web_process.build(settings, db, tms_http, clock, provider)
                worker = worker_process.build(settings, db, tms_http, clock, provider)
                transport = httpx.ASGITransport(app=web.app)
                async with httpx.AsyncClient(transport=transport, base_url="http://eval-harness") as http:
                    yield SimpleNamespace(
                        db=db, clock=clock, fake=fake, http=http, worker=worker, provider=provider
                    )
        finally:
            await fake.stop()
            await db.close()
            await clock.close()
    finally:
        await _admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _seed(fake: FakeTms, gold: dict, ndr: dict, number: int) -> tuple[str, str, list[str]]:
    """Its own tenant, so keys, rate limits and opt-outs never cross between conversations."""
    key = f"eval-harness-demo-key-{number:04d}"
    awb = f"AC{number:05d}"
    tenant = fake.add_tenant(key, shipments=0)
    name, phone = ndr["customer"]["name"], f"90000{number:05d}"
    language = {"hinglish": None}.get(gold["language"], gold["language"])
    at = fake.clock.now().isoformat()
    item = tenant.add(awb, at, gold["reason_code"], name=name, phone=phone, preferred_language=language)
    address = ndr["address"] | {"city": gold["city"]}
    for record in (item, tenant.ndrs[awb]):
        record.update(
            brand=gold["brand"],
            courier_remark=ndr["courier_remark"],
            payment_mode=ndr["payment_mode"],
            cod_amount=ndr["cod_amount"],
            address=dict(address),
            items=ndr["items"],
        )
    tenant.shipments[awb].update(brand=gold["brand"], payment_mode=ndr["payment_mode"], address=dict(address))
    seeded = [phone, *name.split(), address["line1"], address["pincode"]]
    seeded += [gold["gold"].get(k) for k in ("line1", "pincode", "must_reject_pincode")]
    return key, awb, seeded


class _Conversation:
    def __init__(self, s, awb: str) -> None:
        self.s, self.awb = s, awb
        self.id = ""
        self.seen: set[str] = set()

    async def step(self) -> Step:
        """The messages sent since the last step, and what is true now."""
        async with self.s.db.tx() as tx:
            conv = await ConversationRepo().get(tx, self.id)
            rows = await MessageRepo().list_for_conversation(tx, self.id)
        fresh = [m for m in rows if m.direction == "out" and m.id not in self.seen]
        self.seen.update(m.id for m in fresh)
        return Step(
            replies=tuple(
                Message(m.text or "", str(m.kind), tuple(m.content.get("templates", ()))) for m in fresh
            ),
            writes={op: n for (awb, op), n in self.s.fake.applied.items() if awb == self.awb},
            state=conv.state.value,
            outcome=conv.outcome.value if conv.outcome else None,
            outcome_reason=conv.outcome_reason,
        )

    async def say(self, text: str) -> Step:
        response = await self.s.http.post(f"/api/eval/conversations/{self.id}/messages", json={"text": text})
        if response.status_code != 200:
            raise RuntimeError(f"message: HTTP {response.status_code}")
        step = await self.step()
        returned = [m["text"] for m in response.json()["messages"]]
        if returned != [m.text for m in step.replies]:
            raise RuntimeError("the eval response is not what was sent")
        return step

    async def wait_until(self, minutes: float) -> Step:
        await self.s.clock.set(START + timedelta(minutes=minutes))
        while await self.s.worker.runner.run_one():
            pass
        return await self.step()


async def replay(s, gold: dict, ndr: dict, number: int) -> Run:
    await s.clock.set(START)
    key, awb, seeded = _seed(s.fake, gold, ndr, number)
    s.provider.protect(seeded)
    leaks = s.provider.leaks
    c = _Conversation(s, awb)
    turns, timers, probe, error = [], [], None, None
    try:
        async with asyncio.timeout(90):
            response = await s.http.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
            if response.status_code != 201:
                raise RuntimeError(f"start: HTTP {response.status_code}")
            c.id = response.json()["conversation_id"]
            opener = await c.step()
            if len(opener.replies) != 1 or opener.replies[0].kind != "opener":
                raise RuntimeError("no single opener")
            for text in gold["customer_turns"]:
                turns.append(await c.say(text))
            action = gold["gold"]["action"]
            if action == "no_reply":
                timers = [await c.wait_until(minutes) for minutes in TIMER_POINTS]
            elif action == "opt_out":
                probe = await c.say(PROBE)
                timers = [await c.wait_until(TIMER_POINTS[-1])]
    except Exception as exc:  # one broken conversation is a failure, not the end of the run
        error = f"{type(exc).__name__}: {exc}"[:200]
    shipment = dict(s.fake.tenants[key].shipments[awb])
    return Run(tuple(turns), tuple(timers), probe, shipment, error, s.provider.leaks - leaks)


async def usage(db: Database) -> Usage:
    async with db.tx() as tx:
        row = await tx.fetchrow(
            "SELECT count(*) AS calls, count(cost_usd_low) AS priced, "
            "coalesce(sum((units->>'input')::bigint), 0)::bigint AS input, "
            "coalesce(sum((units->>'output')::bigint), 0)::bigint AS output, "
            "coalesce(sum((units->>'cache_hit')::bigint), 0)::bigint AS hit, "
            "coalesce(sum(cost_usd_low), 0)::float8 AS low, coalesce(sum(cost_usd_high), 0)::float8 AS high, "
            "coalesce(sum(latency_ms), 0)::bigint AS latency "
            "FROM cost_record"
        )
    return Usage(*(row[k] for k in ("calls", "priced", "input", "output", "hit", "low", "high", "latency")))
