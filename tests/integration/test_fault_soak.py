"""Fault soak: 1,000 outcomes through ingestion, the job queue, the conversation turns, the ledger,
the executor and reconciliation against the fake TMS with 15% 5xx and 5% lost responses on writes.

Time is virtual and every random choice is seeded, so a run repeats. On top of the random faults,
some turns "crash" just before or just after the TMS call, and for a few shipments the write never
gets through. Expected: the TMS never applies anything twice, and every conversation ends closed or
handed to the desk with every write final.
"""
# ruff: noqa: F811  (fixtures are imported by name from virtual_time)

import random
from collections import Counter, defaultdict
from datetime import timedelta
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

from app import worker as worker_process
from app.channels.inbound import InboundRouter
from app.channels.port import InboundMessage
from app.config import Settings
from app.core.crypto import Crypto
from app.core.enums import ChannelName
from app.core.ids import new_ulid
from app.db.repos.contacts import ContactRepo
from app.domain.brands import seed_brands
from app.recorder.recorder import Recorder
from app.tms.client import make_http_client

from .fake_tms import FakeTms
from .test_conversation import KEY, OWN, ScriptedProvider
from .virtual_time import clock, db  # noqa: F401

SEED = 20261224
OUTCOMES = 1000
ERROR_RATE, LOST_RATE = 0.15, 0.05

# name -> (share, NDR reason, what the customer says)
SCRIPTS = {
    "reattempt": (38, "CUSTOMER_NOT_REACHABLE", ("day after tomorrow morning", "yes")),
    "address": (15, "ADDRESS_ISSUE", ("flat 2, Green Lane, near City Mall, pincode 411045", "yes")),
    "prepaid": (15, "COD_NOT_READY", ("ok switch me to online", "yes")),
    "rto": (15, "CUSTOMER_REFUSED", ("I never ordered this. Cancel it.", "yes")),
    "book_then_stop": (10, "CUSTOMER_NOT_REACHABLE", ("day after tomorrow morning", "yes", "STOP")),
    "stop": (5, "CUSTOMER_NOT_REACHABLE", ("STOP",)),
}
CRASH_SHARE = 0.03  # of the turns that reach the TMS
DEAD_END_SHARE = 0.01  # shipments whose writes always fail


class Crashed(RuntimeError):
    pass


class FaultyTms(FakeTms):
    """Also records the idempotency keys, and can refuse every write of chosen shipments."""

    def __init__(self, clock, **kwargs) -> None:
        super().__init__(clock, **kwargs)
        self.dead_ends: set[str] = set()
        self.keys: dict[tuple[str, str], set[str]] = defaultdict(set)

    def _handle(self, method, target, headers, raw):
        if method == "POST" and target.startswith("/v1/shipments/"):
            awb, operation = target.split("/")[3:5]
            self.keys[awb, operation].add(headers.get("idempotency-key"))
            if awb in self.dead_ends:
                return 500, {"error": {"code": "INTERNAL", "message": "internal"}}, {}
        return super()._handle(method, target, headers, raw)


def seed_everything(monkeypatch) -> None:
    """The services make their own generators for backoff and jitter."""
    from app.jobs import queue
    from app.tms import client, limiter
    from app.writeback import executor

    seeded = SimpleNamespace(Random=lambda *_: random.Random(SEED))
    for module in (client, limiter, queue, executor):
        monkeypatch.setattr(module, "random", seeded)


async def count(db, sql: str) -> int:
    async with db.tx() as tx:
        return await tx.fetchval(sql)


@pytest.mark.timeout(900)
async def test_a_thousand_outcomes_under_faults_have_no_double_effect(db, clock, monkeypatch) -> None:
    seed_everything(monkeypatch)
    plan = random.Random(SEED)
    fake = FaultyTms(clock, seed=SEED)
    await fake.start()
    await seed_brands(db)
    tenant = fake.add_tenant(OWN, shipments=0)

    names = plan.choices(list(SCRIPTS), weights=[s[0] for s in SCRIPTS.values()], k=OUTCOMES)
    customers = []
    for i, name in enumerate(names):
        awb = f"SOAK{i:06d}"
        tenant.add(awb, fake._now(), SCRIPTS[name][1], phone=f"98{i:08d}")
        customers.append((awb, name))
        if plan.random() < DEAD_END_SHARE:
            fake.dead_ends.add(awb)

    never = timedelta(days=30)  # no reminder or handover timer during the run
    settings = Settings(
        tms_api_key=SecretStr(OWN),
        tms_base_url=fake.url,
        pii_encryption_key=SecretStr(KEY),
        no_reply_reminder_delay=never,
        no_reply_handover_delay=never,
        _env_file=None,
    )
    crypto = Crypto(SecretStr(KEY))
    crashes: Counter = Counter()
    crash_next: list[str] = []
    try:
        async with make_http_client(fake.url) as http:
            worker = worker_process.build(settings, db, http, clock, ScriptedProvider())
            inbound = InboundRouter(db, Recorder(), worker.runner._queue, clock, ContactRepo(crypto))
            writeback = worker.turns._writeback
            send = writeback._send

            async def send_or_die(*args, **kwargs):
                mode = crash_next.pop() if crash_next else None
                if mode == "before":
                    crashes[mode] += 1
                    raise Crashed()
                response = await send(*args, **kwargs)
                if mode == "after":  # the TMS has applied it and the process never hears
                    crashes[mode] += 1
                    raise Crashed()
                return response

            monkeypatch.setattr(writeback, "_send", send_or_die)

            async def drain() -> None:
                while await worker.runner.run_one():
                    pass

            # ingestion, then the openers through their jobs
            while (await worker.poller._store.state()).load_completed_at is None:
                await clock.sleep(await worker.poller.step())
            await worker.poller.close()
            await drain()
            async with db.tx() as tx:
                conversations = {
                    r["awb"]: r["id"]
                    for r in await tx.fetch(
                        "SELECT n.awb, c.id FROM conversation c JOIN ndr_event n USING (tenant_ref, ndr_id)"
                    )
                }
            assert len(conversations) == OUTCOMES

            fake.error_rate, fake.lost_rate = ERROR_RATE, LOST_RATE
            for awb, name in customers:
                for text in SCRIPTS[name][2]:
                    if text in ("yes", "STOP") and plan.random() < CRASH_SHARE:
                        crash_next.append(plan.choice(("before", "after")))
                    await inbound.accept(
                        InboundMessage(
                            ChannelName("webchat"), conversations[awb], new_ulid(), text, clock.now()
                        )
                    )
                    await drain()
                    crash_next.clear()
                if plan.random() < 0.05:
                    await worker.maintenance.run_once()

            # the retry schedule runs out 60 minutes after the first attempt
            unfinished = (
                "SELECT (SELECT count(*) FROM write_action WHERE status IN ('pending','sent')) "
                "+ (SELECT count(*) FROM conversation WHERE state IN ('WRITING','STOPPING')) "
                "+ (SELECT count(*) FROM job WHERE status IN ('queued','running') "
                "AND kind NOT IN ('reminder','handover'))"
            )
            for _ in range(200):
                await clock.sleep(120)
                await worker.maintenance.run_once()
                await drain()
                if not await count(db, unfinished):
                    break
            assert await count(db, unfinished) == 0

            await check(db, fake, customers, conversations, crashes)
    finally:
        await fake.stop()


async def check(db, fake, customers, conversations, crashes) -> None:
    async with db.tx() as tx:
        writes = await tx.fetch("SELECT conversation_id, awb, action, status, reject_code FROM write_action")
        rows = {
            r["id"]: r
            for r in await tx.fetch(
                "SELECT c.id, c.state, c.outcome, c.needs_ops, c.needs_ops_reason, k.opted_out "
                "FROM conversation c JOIN ndr_event n USING (tenant_ref, ndr_id) "
                "JOIN customer_contact k ON k.id = n.contact_id"
            )
        }
        dead = await tx.fetchval("SELECT count(*) FROM job WHERE status = 'dead'")
    operation = {"payment_mode": "payment-mode", "opt_out": "opt-out"}
    ledger = {(w["awb"], operation.get(w["action"], w["action"])): w for w in writes}

    statuses = Counter(w["status"] for w in writes)
    ends = Counter((row["state"], row["outcome"], row["needs_ops_reason"]) for row in rows.values())
    posts = sum(method == "POST" for method, _ in fake.requests)
    rejected = Counter((w["action"], w["reject_code"]) for w in writes if w["status"] == "rejected")
    print(
        f"\nsoak: {len(rows)} outcomes, {len(writes)} writes {dict(statuses)}; crashes {dict(crashes)}; "
        f"dead-end shipments {len(fake.dead_ends)}\n"
        f"soak: TMS requests {len(fake.requests)} (POST {posts}), responses {dict(fake.statuses)}\n"
        f"soak: ends {sorted(ends.items(), key=str)}\n"
        f"soak: rejected {dict(rejected)}"
    )

    # one row and one key per shipment and action, and never a second effect
    assert len(ledger) == len(writes)
    assert {pair: n for pair, n in fake.applied.items() if n > 1} == {}
    assert {pair: keys for pair, keys in fake.keys.items() if len(keys) != 1} == {}
    assert set(fake.applied) <= set(ledger), "an effect with no write"

    for pair, w in ledger.items():
        row = rows[w["conversation_id"]]
        match w["status"]:
            case "confirmed" | "reconciled":
                assert fake.applied[pair] == 1, (pair, w["status"])
            case "rejected":
                assert fake.applied[pair] == 0, pair
            case "failed":  # given up: the desk must know
                assert row["needs_ops"], (pair, dict(row))
            case other:
                pytest.fail(f"{pair} is still {other}")

    for awb, name in customers:
        row = rows[conversations[awb]]
        settled = row["state"] == "CLOSED" and row["outcome"] is not None
        handed_over = row["state"] == "HANDED_OVER" and row["needs_ops"]
        assert settled or handed_over, (awb, name, dict(row))
        if name in ("stop", "book_then_stop"):
            assert row["opted_out"], awb
            assert fake.applied[awb, "opt-out"] == 1 or row["needs_ops"], (awb, dict(row))

    assert not rejected["reattempt", "OPTED_OUT"]  # SD-46: STOP never overtakes a booking

    # the run really was faulty
    assert fake.statuses["lost"] >= 0.03 * posts
    assert fake.statuses[500] >= 0.12 * len(fake.requests)
    assert crashes["before"] and crashes["after"] and statuses["failed"]
    assert dead == 0
    assert max(fake.per_minute.values()) <= fake.limit
