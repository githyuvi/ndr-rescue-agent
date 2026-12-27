"""Phase 01 against a real PostgreSQL: constraints, lease, timeline, NOTIFY and every repository."""

import asyncio
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import asyncpg
import pytest
from pydantic import SecretStr

from app.core.crypto import Crypto
from app.core.enums import (
    Action,
    AlertKind,
    Flow,
    JobKind,
    Mode,
    ReasonReading,
    Source,
    State,
    TimelineType,
    WriteStatus,
)
from app.core.ids import new_ulid
from app.core.records import (
    ConversationChanges,
    NewConversation,
    NewInbound,
    NewJob,
    NewNdr,
    NewOutbound,
    NewWrite,
    PollStateRow,
    Sealed,
    StopPlan,
)
from app.db.errors import FencingLost
from app.db.migrate import applied_versions, migrate, migration_files
from app.db.pool import Database, connect_dedicated
from app.db.repos.access import BrandRepo, SessionRepo, UserRepo
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationFilter, ConversationRepo
from app.db.repos.history import CostRepo, TimelineRepo
from app.db.repos.ingestion import PollStateRepo
from app.db.repos.jobs import JobRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.ops import AlertRepo, HeartbeatRepo, PincodeCacheRepo, RateRepo
from app.db.repos.shipments import NdrRepo, SeenNdr, ShipmentRepo, UnseenNdr
from app.db.repos.write import WriteRepo
from app.llm.registry import MODELS
from app.llm.types import CostRange, Usage
from app.recorder.details import UnmaskedDetail
from app.recorder.events import ConversationUpdated
from app.recorder.recorder import Recorder

ROOT = Path(__file__).resolve().parents[2]
CRYPTO = Crypto(SecretStr("A" * 43 + "="))
CONVERSATIONS, CONTACTS, MESSAGES = ConversationRepo(), ContactRepo(CRYPTO), MessageRepo()
NDRS, SHIPMENTS, WRITES, JOBS = NdrRepo(), ShipmentRepo(), WriteRepo(), JobRepo()
TENANT = "abcd1234"


def now() -> datetime:
    return datetime.now(UTC)


def recorder() -> Recorder:
    return Recorder()


def sealed(text: str) -> Sealed:
    return Sealed.model_validate(CRYPTO.seal(text))


async def seed_ndr(tx, ndr_id="NDR1", awb="AWB1", phone="9876500001", **extra):
    contact = await CONTACTS.upsert(tx, TENANT, phone, "Asha", "hi")
    await SHIPMENTS.ensure(tx, TENANT, awb)
    ndr = NewNdr(
        tenant_ref=TENANT,
        ndr_id=ndr_id,
        awb=awb,
        brand="BrandA",
        reason_code="ADDRESS_ISSUE",
        attempt_no=1,
        attempted_at=now(),
        payment_mode="COD",
        cod_amount=Decimal("499.00"),
        contact_id=contact.id,
        address=sealed('{"line1": "x"}'),
        items=[{"sku": "S1", "name": "Shirt", "qty": 1}],
        first_contact_deadline=now() + timedelta(minutes=30),
        is_new=True,
        **extra,
    )
    inserted = await NDRS.upsert(tx, ndr)
    return contact, ndr, inserted


def new_conversation(ndr_id="NDR1", **extra) -> NewConversation:
    return NewConversation(
        id=new_ulid(), tenant_ref=TENANT, ndr_id=ndr_id, channel="webchat", flow=Flow.ADDRESS, **extra
    )


async def seed_conversation(db, **kwargs):
    async with db.tx() as tx:
        await seed_ndr(tx)
        return await CONVERSATIONS.insert(tx, new_conversation(**kwargs))


def new_write(conversation_id: str, action=Action.REATTEMPT, key="k1") -> NewWrite:
    return NewWrite(
        id=new_ulid(),
        conversation_id=conversation_id,
        tenant_ref=TENANT,
        ndr_id="NDR1",
        awb="AWB1",
        action=action,
        payload=sealed("{}"),
        payload_hash="0" * 16,
        idempotency_key=key,
        key_ref="own",
        source="agent",
    )


def outbound(conversation_id: str, kind="reply", text="hello") -> NewOutbound:
    return NewOutbound(
        id=new_ulid(),
        conversation_id=conversation_id,
        channel="webchat",
        author="agent",
        kind=kind,
        text=text,
    )


def job(kind=JobKind.FIRST_CONTACT, priority=2, due_in=-1.0, sort_in=0.0, **extra) -> NewJob:
    return NewJob(
        kind=kind,
        priority=priority,
        due_at=now() + timedelta(seconds=due_in),
        sort_at=now() + timedelta(seconds=sort_in),
        **extra,
    )


# ----- migrations -----


async def test_migrations_apply_once_and_rerun_does_nothing(make_database):
    url = await asyncio.to_thread(make_database)
    first, second = await connect_dedicated(url), await connect_dedicated(url)
    try:
        assert await applied_versions(first) == set()
        results = await asyncio.gather(migrate(first), migrate(second))
        assert sorted(results) == [[], ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008"]]
        assert await migrate(first) == []
        assert await applied_versions(first) == {version for version, _ in migration_files()}
        tables = await first.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        assert {r["tablename"] for r in tables} == {
            "schema_migrations", "eval_key", "brand_config", "ops_user", "ops_session", "customer_session",
            "customer_contact", "shipment", "ndr_event", "conversation", "message", "write_action",
            "timeline_event", "cost_record", "job", "poll_state", "rate_key", "rate_window",
            "pincode_cache", "process_heartbeat", "alert", "feed_item_parked",
        }  # fmt: skip
    finally:
        await first.close()
        await second.close()


def test_cli_migrate(make_database, tmp_path):
    env = dict(os.environ, DATABASE_URL=make_database(), NDR_ENV_FILE=str(tmp_path / "none"))

    def run() -> str:
        result = subprocess.run(
            [sys.executable, "-m", "app.cli", "migrate"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    assert run() == "migrations: applied 0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008"
    assert run() == "migrations: up to date"


# ----- uniqueness -----


async def test_one_active_conversation_per_ndr(db):
    async with db.tx() as tx:
        await seed_ndr(tx)

    async def insert():
        async with db.tx() as tx:
            return await CONVERSATIONS.insert(tx, new_conversation())

    results = await asyncio.gather(insert(), insert())
    (created,) = [r for r in results if r is not None]
    async with db.tx() as tx:
        assert await CONVERSATIONS.insert(tx, new_conversation()) is None
        # the transaction is still usable after the refusal
        assert (await CONVERSATIONS.get_active_for_ndr(tx, TENANT, "NDR1")).id == created.id
        await tx.execute("UPDATE conversation SET state = 'CLOSED' WHERE id = $1", created.id)
        assert await CONVERSATIONS.insert(tx, new_conversation()) is not None


async def test_one_active_write_per_ndr_and_action(db):
    conv = await seed_conversation(db)

    async def insert():
        async with db.tx() as tx:
            row = await WRITES.insert(tx, new_write(conv.id))
            await asyncio.sleep(0.05)  # keep the transaction open so that the two really overlap
            return row

    results = await asyncio.gather(insert(), insert())
    (first,) = [r for r in results if r is not None]
    async with db.tx() as tx:
        assert await WRITES.insert(tx, new_write(conv.id)) is None
        assert await WRITES.insert(tx, new_write(conv.id, Action.RTO, "k2")) is not None
        assert await WRITES.settle(tx, first.id, WriteStatus.REJECTED, reject_code="BAD_DATE")
        # a rejected row does not block, and the same idempotency key may be used again
        assert await WRITES.insert(tx, new_write(conv.id)) is not None


# ----- lease and fencing -----


async def test_lease_expiry_and_fencing(db):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        first = await CONVERSATIONS.try_acquire_lease(tx, conv.id, "a", 60)
    async with db.tx() as tx:
        assert await CONVERSATIONS.try_acquire_lease(tx, conv.id, "b", 60) is None
    async with db.tx() as tx:
        await tx.execute("UPDATE conversation SET lease_until = now() - interval '1 second'")
    async with db.tx() as tx:
        second = await CONVERSATIONS.try_acquire_lease(tx, conv.id, "a", 60)  # same owner name
    assert second.token == first.token + 1

    with pytest.raises(FencingLost):
        async with db.tx() as tx:
            await WRITES.insert(tx, new_write(conv.id))
            await CONVERSATIONS.commit_fenced(tx, conv.id, first, ConversationChanges(state=State.WRITING))
    async with db.tx() as tx:
        assert await WRITES.list_for_conversation(tx, conv.id) == []  # the outbox row went with it
        await CONVERSATIONS.release_lease(tx, conv.id, first)  # a stale release does nothing
        assert await CONVERSATIONS.try_acquire_lease(tx, conv.id, "c", 60) is None
        await CONVERSATIONS.release_lease(tx, conv.id, second)
        assert await CONVERSATIONS.try_acquire_lease(tx, conv.id, "c", 60) is not None


async def test_takeover_survives_a_commit(db):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        user = await UserRepo().upsert(tx, "Desk1", "hash", "desk")
        lease = await CONVERSATIONS.try_acquire_lease(tx, conv.id, "worker", 60)
    async with db.tx() as tx:
        version = await CONVERSATIONS.set_mode(
            tx,
            conv.id,
            expected_version=conv.version,
            mode=Mode.HUMAN,
            assigned_to=user,
            allow_from_user=user,
        )
    assert version == conv.version + 1
    plan = StopPlan(created_at=now(), steps_done=["opt_out"])
    changes = ConversationChanges(
        state=State.STOPPING, tries={"day": 2}, declined=("prepaid",), stop_plan=plan, draft=sealed("{}")
    )
    async with db.tx() as tx:
        assert await CONVERSATIONS.commit_fenced(tx, conv.id, lease, changes) == version + 1
        row = await CONVERSATIONS.get(tx, conv.id)
        assert (row.mode, row.assigned_to, row.state) == (Mode.HUMAN, user, State.STOPPING)
        assert row.tries == {"day": 2} and row.declined == ("prepaid",) and row.stop_plan == plan
        assert row.draft.reveal(CRYPTO) == "{}" and row.outcome is None
        # clearing a field writes NULL; unset fields stay
        await CONVERSATIONS.commit_fenced(tx, conv.id, lease, ConversationChanges(stop_plan=None, draft=None))
        row = await CONVERSATIONS.get(tx, conv.id)
        assert row.stop_plan is None and row.draft is None and row.tries == {"day": 2}


async def test_set_mode_refuses_a_stale_version_and_another_user(db):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        one = await UserRepo().upsert(tx, "one", "h", "desk")
        two = await UserRepo().upsert(tx, "two", "h", "desk")

        async def set_mode(version, mode, assigned, allow):
            return await CONVERSATIONS.set_mode(
                tx,
                conv.id,
                expected_version=version,
                mode=mode,
                assigned_to=assigned,
                allow_from_user=allow,
            )

        assert await set_mode(99, Mode.HUMAN, one, one) is None
        assert await set_mode(1, Mode.HUMAN, one, one) == 2
        assert await set_mode(2, Mode.HUMAN, two, two) is None
        assert await set_mode(None, Mode.AGENT, None, two) is None
        assert await set_mode(None, Mode.AGENT, None, None) == 3  # ops lead


# ----- timeline, cost, NOTIFY, alerts -----


async def test_timeline_is_append_only_and_refuses_unmasked_details(db):
    async with db.tx() as tx:
        await recorder().timeline(
            tx,
            tenant_ref=TENANT,
            awb="AWB1",
            type=TimelineType.NDR_INGESTED,
            source=Source.INGESTION,
            details={"reason_code": "ADDRESS_ISSUE", "attempt_no": 1},
        )
    for sql in ("UPDATE timeline_event SET awb = 'x'", "DELETE FROM timeline_event"):
        with pytest.raises(asyncpg.RaiseError, match="append-only"):
            async with db.tx() as tx:
                await tx.execute(sql)
    with pytest.raises(UnmaskedDetail):
        async with db.tx() as tx:
            await SHIPMENTS.ensure(tx, TENANT, "AWB9")
            await recorder().timeline(
                tx,
                tenant_ref=TENANT,
                awb="AWB9",
                type=TimelineType.MESSAGE_IN,
                source=Source.SYSTEM,
                details={"text": "12 MG Road, near the park"},
            )
    async with db.tx() as tx:
        assert await SHIPMENTS.get(tx, TENANT, "AWB9") is None  # the whole transaction rolled back
        (event,) = await TimelineRepo().list_for_awb(tx, TENANT, "AWB1")
        assert event.details == {"reason_code": "ADDRESS_ISSUE", "attempt_no": 1}
        assert await TimelineRepo().list_for_awb(tx, None, "AWB1", after_id=event.id) == []


async def test_notify_is_dropped_on_rollback(db):
    listener = await db.connect_dedicated()
    received: asyncio.Queue[str] = asyncio.Queue()
    try:
        await listener.add_listener("rescue_events", lambda *args: received.put_nowait(args[3]))
        with pytest.raises(RuntimeError):
            async with db.tx() as tx:
                await recorder().notify(tx, ConversationUpdated(conversation_id="rolled-back"))
                raise RuntimeError("abort")
        async with db.tx() as tx:
            await recorder().notify(tx, ConversationUpdated(conversation_id="committed"))
            await asyncio.sleep(0.1)
            assert received.empty()  # nothing before the commit
        assert "committed" in await asyncio.wait_for(received.get(), 2)
        await asyncio.sleep(0.1)
        assert received.empty()
    finally:
        await listener.close()


async def test_cost_records_and_totals(db):
    conv = await seed_conversation(db)
    units = {"provider": "deepseek", "model": "deepseek-flash", "input": 1000, "output": 200, "cache_hit": 0}
    cost = CostRange(Decimal("0.00027000"), Decimal("0.00054000"))
    async with db.tx() as tx:
        for latency in (5, None):
            await recorder().cost(tx, conversation_id=conv.id, units=units, cost=cost, latency_ms=latency)
        total = CostRange(Decimal("0.00054000"), Decimal("0.00108000"))
        assert await CostRepo().totals(tx, [conv.id]) == {conv.id: total}
        await tx.execute(
            "INSERT INTO cost_record (conversation_id, component, units) VALUES ($1,'llm','{}')", conv.id
        )
        assert await CostRepo().totals(tx, [conv.id]) == {conv.id: None}


async def test_alerts_raise_once_and_clear(db):
    rec, alerts = recorder(), AlertRepo()
    async with db.tx() as tx:
        await rec.raise_alert(tx, AlertKind.JOBS_DEAD, {"job_id": 1, "kind": "reminder"})
        since = (await alerts.list_active(tx))[0]["since"]
    async with db.tx() as tx:
        await rec.raise_alert(tx, AlertKind.JOBS_DEAD, {"job_id": 2})
        active = {"kind": "jobs_dead", "since": since, "detail": {"job_id": 2}}
        assert await alerts.list_active(tx) == [active]
        await rec.clear_alert(tx, AlertKind.JOBS_DEAD)
        assert await alerts.list_active(tx) == []
        assert await alerts.raise_(tx, "jobs_dead", {}) is True


# ----- messages -----


async def test_inbound_dedupe_delivery_and_pickup(db):
    conv = await seed_conversation(db)
    inbound = NewInbound(
        id=new_ulid(), conversation_id=conv.id, channel="webchat", external_id="c-1", text="hi"
    )
    async with db.tx() as tx:
        stored = await MESSAGES.insert_inbound(tx, inbound)
        assert await MESSAGES.insert_inbound(tx, inbound.model_copy(update={"id": new_ulid()})) is None
        assert (await MESSAGES.get_by_external_id(tx, "webchat", "c-1")).id == stored.id
        assert await MESSAGES.mark_processed(tx, stored.id)
        assert not await MESSAGES.mark_processed(tx, stored.id)
        assert await MESSAGES.has_inbound_since(tx, conv.id, now() - timedelta(minutes=1))

        opener = await MESSAGES.insert_outbound(tx, outbound(conv.id, "opener", "one"))
        second = await MESSAGES.insert_outbound(tx, outbound(conv.id, "reminder", "two"))
        blocked = await MESSAGES.insert_outbound(tx, outbound(conv.id))
        assert [m.id for m in await MESSAGES.list_visible(tx, conv.id)] == [stored.id]
        assert [m.id for m in await MESSAGES.stale_queued(tx, -1)] == [opener.id, second.id, blocked.id]
        assert await MESSAGES.mark_blocked(tx, blocked.id, "human_mode")
        assert not await MESSAGES.mark_sent(tx, blocked.id, None, "sent")
        assert await MESSAGES.mark_sent(tx, opener.id, "ext-1", "sent")
        assert await MESSAGES.mark_sent(tx, second.id, None, "sent")
        assert await MESSAGES.has_sent_kind(tx, conv.id, "reminder")
        assert [m.id for m in await MESSAGES.list_visible(tx, conv.id, after=stored.id)] == [
            opener.id,
            second.id,
        ]
        assert await MESSAGES.unread_count(tx, conv.id) == 2
        assert [m.id for m in await MESSAGES.recent_visible(tx, conv.id, 2)] == [opener.id, second.id]

        changed = await MESSAGES.mark_delivered(tx, conv.id, [opener.id, stored.id], now())
        assert [m.id for m in changed] == [opener.id]
        assert await MESSAGES.apply_status(tx, "webchat", "ext-1", "sent", None) is None
        assert await MESSAGES.apply_status(tx, "webchat", "ext-1", "failed", "x:1") is None
        assert (await MESSAGES.apply_status(tx, "webchat", "ext-1", "read", None)).delivery == "read"
        assert await MESSAGES.apply_status(tx, "webchat", "ext-1", "delivered", None) is None
        assert [m.id for m in await MESSAGES.mark_read(tx, conv.id, second.id, now())] == [second.id]
        assert await MESSAGES.unread_count(tx, conv.id) == 0

        waiting = []
        for text in ("a", "b", "c"):
            message = await MESSAGES.insert_outbound(tx, outbound(conv.id, text=text))
            await MESSAGES.mark_sent(tx, message.id, None, "awaiting_pickup")
            waiting.append(message.id)
        assert [m.id for m in await MESSAGES.take_awaiting_pickup(tx, conv.id)] == waiting
        assert await MESSAGES.take_awaiting_pickup(tx, conv.id) == []
        assert len(await MESSAGES.list_for_conversation(tx, conv.id)) == 7
        assert (await MESSAGES.get(tx, blocked.id)).block_reason == "human_mode"
        assert await MESSAGES.mark_failed(tx, blocked.id, "unknown:1") is False

        contact_id = (await NDRS.get(tx, TENANT, "NDR1")).contact_id
        assert not await MESSAGES.stop_confirm_sent_to_contact(tx, contact_id)
        stop = await MESSAGES.insert_outbound(tx, outbound(conv.id, "stop_confirm"))
        await MESSAGES.mark_sent(tx, stop.id, None, "sent")
        assert await MESSAGES.stop_confirm_sent_to_contact(tx, contact_id)


# ----- jobs -----


async def test_job_order_dedupe_and_requeue(db):
    async with db.tx() as tx:
        backlog = await JOBS.insert(tx, job(priority=4, sort_in=-100))
        later = await JOBS.insert(tx, job(sort_in=600))
        sooner = await JOBS.insert(tx, job(sort_in=300, dedupe_key="first_contact:c1"))
        await JOBS.insert(tx, job(priority=0, due_in=600))  # not due
        assert await JOBS.insert(tx, job(dedupe_key="first_contact:c1")) is None
    claimed = []
    for _ in range(3):
        async with db.tx() as tx:
            claimed.append((await JOBS.claim(tx, "w")).id)
    assert claimed == [sooner, later, backlog]
    async with db.tx() as tx:
        assert await JOBS.claim(tx, "w") is None
        assert not await JOBS.complete(tx, sooner, "someone-else")
        assert await JOBS.complete(tx, sooner, "w")
        assert await JOBS.insert(tx, job(dedupe_key="first_contact:c1")) is not None
        assert await JOBS.requeue(tx, later, "w", 0)
        assert (await JOBS.get(tx, later)).attempts == 0
        failed = await JOBS.fail(tx, backlog, "w", delay_s=60, last_error="ValueError")
        assert (failed.status, failed.attempts, failed.last_error) == ("queued", 1, "ValueError")
        assert await JOBS.delete_done(tx, older_than_days=0) == 0  # finished in this transaction
    async with db.tx() as tx:
        assert await JOBS.delete_done(tx, older_than_days=0) == 1


async def test_concurrent_claimers_run_each_job_once(db):
    async with db.tx() as tx:
        for _ in range(100):
            await JOBS.insert(tx, job())

    async def drain() -> list[int]:
        done = []
        while True:
            async with db.tx() as tx:
                claimed = await JOBS.claim(tx, "w")
            if claimed is None:
                return done
            done.append(claimed.id)

    results = await asyncio.gather(*[drain() for _ in range(8)])
    ids = [i for r in results for i in r]
    assert len(ids) == len(set(ids)) == 100


async def test_a_job_that_keeps_crashing_dies(db):
    async with db.tx() as tx:
        job_id = await JOBS.insert(tx, job(max_attempts=2))
    for attempt in (1, 2):
        async with db.tx() as tx:
            assert await JOBS.kill_exhausted(tx) == []
            assert (await JOBS.claim(tx, f"w{attempt}", lock_s=-1)).attempts == attempt
    async with db.tx() as tx:
        assert await JOBS.claim(tx, "w3") is None
        (dead,) = await JOBS.kill_exhausted(tx)
        assert (dead.id, dead.status) == (job_id, "dead")
        assert await JOBS.died_since(tx) == 1


# ----- limiter, caches and the remaining repositories -----


async def avoid_minute_end(db):
    async with db.tx() as tx:
        second = await tx.fetchval("SELECT extract(second FROM now())::float8")
    if second > 50:
        await asyncio.sleep(60.5 - second)


async def test_rate_window_ceilings_and_block(db):
    await avoid_minute_end(db)
    rates = RateRepo()

    async def admit(priority, ceiling):
        async with db.tx() as tx:
            return await rates.try_admit(tx, "own:x", priority, ceiling)

    p2 = await asyncio.gather(*[admit(2, 12) for _ in range(40)])
    assert sum(c.admitted for c in p2) == 12
    p0 = [await admit(0, 27) for _ in range(20)]
    assert sum(c.admitted for c in p0) == 15 and p0[-1].used == 27
    assert p0[-1].retry_at == p0[-1].window_start + timedelta(minutes=1)
    async with db.tx() as tx:
        assert await tx.fetchval("SELECT used_by_class FROM rate_window") == [15, 0, 12, 0]
        await rates.block(tx, "other", 120)
        long = await tx.fetchval("SELECT blocked_until FROM rate_key WHERE key_label = 'other'")
        await rates.block(tx, "other", 5)
        assert await tx.fetchval("SELECT blocked_until FROM rate_key WHERE key_label = 'other'") == long
    async with db.tx() as tx:
        claim = await rates.try_admit(tx, "other", 0, 27)
        assert not claim.admitted and claim.used == 0 and claim.retry_at == long
        assert await rates.prune(tx, older_than_days=0) >= 1


async def test_ingestion_repositories(db):
    polls = PollStateRepo()
    async with db.tx() as tx:
        contact, ndr, inserted = await seed_ndr(tx)
        assert inserted
        again, _, inserted = await seed_ndr(tx)
        assert not inserted and again.id == contact.id
        assert contact.phone.reveal(CRYPTO) == "919876500001" and contact.name.reveal(CRYPTO) == "Asha"
        row = await NDRS.get(tx, TENANT, "NDR1")
        assert row.items == ndr.items and row.last_seen_open_at is not None and row.cod_amount == 499
        assert (await NDRS.get_many(tx, [(TENANT, "NDR1")]))[(TENANT, "NDR1")].awb == "AWB1"
        later = now() + timedelta(hours=1)
        # stored without the poller, as the eval hooks do: not known to it, and never judged
        assert await NDRS.seen(tx, TENANT, ["NDR1", "NDR2"]) == [SeenNdr("NDR1", open=True, marked=False)]
        assert await NDRS.unseen(tx, TENANT, 9) == []
        assert not await NDRS.any_seen_by(tx, TENANT, ["NDR1"], later)
        await NDRS.seen_open(tx, TENANT, ["NDR1"], 3, later)
        assert await NDRS.seen(tx, TENANT, ["NDR1"]) == [SeenNdr("NDR1", open=True, marked=True)]
        assert not await NDRS.any_seen_by(tx, TENANT, ["NDR1"], now())
        assert await NDRS.any_seen_by(tx, TENANT, ["NDR1"], later)
        await seed_ndr(tx)  # the eval hooks again: the mark stays
        assert await NDRS.unseen(tx, TENANT, 3) == []
        assert await NDRS.unseen(tx, TENANT, 4) == [UnseenNdr("NDR1", "AWB1")]
        await NDRS.set_handled_by_us(tx, TENANT, "NDR1")
        assert (await NDRS.get(tx, TENANT, "NDR1")).handled_by_us
        await NDRS.set_handled_by_us(tx, TENANT, "NDR1", False)  # the conversation was opened again
        assert not (await NDRS.get(tx, TENANT, "NDR1")).handled_by_us
        assert await NDRS.mark_closed(tx, TENANT, "NDR1", later)
        assert not await NDRS.mark_closed(tx, TENANT, "NDR1", later)
        assert await NDRS.unseen(tx, TENANT, 4) == []
        await NDRS.seen_open(tx, TENANT, ["NDR1"], 4, later)
        row = await NDRS.get(tx, TENANT, "NDR1")
        assert (row.tms_status, row.closed_seen_at) == ("open", None)
        await SHIPMENTS.set_status(tx, TENANT, "AWB1", "RTO_CONFIRMED", later)
        await SHIPMENTS.set_status(tx, TENANT, "AWB1", "NDR", now())  # older: ignored
        assert (await SHIPMENTS.get(tx, TENANT, "AWB1")).last_status == "RTO_CONFIRMED"

        assert await CONTACTS.get_fresh_opt_out(tx, contact.id) is False
        assert await CONTACTS.set_opted_out(tx, contact.id)
        assert not await CONTACTS.set_opted_out(tx, contact.id)
        assert await CONTACTS.get_fresh_opt_out(tx, contact.id) is True
        assert (await seed_ndr(tx))[0].opted_out  # an upsert keeps the suppression

        fresh = PollStateRow(tenant_ref=TENANT)
        assert await polls.get(tx, TENANT) == fresh == await polls.lock(tx, TENANT)
        await polls.update(tx, TENANT, sweep_id=1, next_page=40, closed_marker=["NDR9"], last_tail_at=later)
        await polls.update(tx, TENANT, next_page=None)
        saved = await polls.get(tx, TENANT)
        assert (saved.sweep_id, saved.next_page, saved.closed_marker) == (1, None, ["NDR9"])
        assert (saved.last_tail_at, saved.load_completed_at, saved.sweep_doubt) == (later, None, False)
        with pytest.raises(ValueError):
            await polls.update(tx, TENANT, cursor_seq=1)


async def test_conversation_lists_and_outside_lease_columns(db):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        await CONVERSATIONS.record_message_at(tx, conv.id)
        await CONVERSATIONS.record_inbound_at(tx, conv.id, now())
        assert await CONVERSATIONS.set_first_contact_at(tx, conv.id, now())
        assert not await CONVERSATIONS.set_first_contact_at(tx, conv.id, now())
        everything = ConversationFilter()
        (row,) = await CONVERSATIONS.list_page(tx, everything, after=None, limit=10)
        assert await CONVERSATIONS.list_page(tx, everything, after=(row.updated_at, row.id), limit=10) == []
        full = ConversationFilter(
            state=State.NEW,
            mode=Mode.AGENT,
            needs_ops=False,
            is_new=True,
            brand="BrandA",
            reason_code="ADDRESS_ISSUE",
            channel="webchat",
            q="AWB1",
        )
        assert len(await CONVERSATIONS.list_page(tx, full, after=None, limit=10)) == 1
        other = ConversationFilter(q="nothing")
        assert await CONVERSATIONS.list_page(tx, other, after=None, limit=10) == []
        phone_hash = CRYPTO.phone_hash("9876500001")
        assert [c.id for c in await CONVERSATIONS.list_for_contact(tx, TENANT, phone_hash)] == [conv.id]
        assert await CONVERSATIONS.list_for_contact(tx, "ffffffff", phone_hash) == []


@pytest.mark.parametrize(
    ("raw", "understood", "listed"),
    [
        ("ADDRESS_ISSUE", None, {"ADDRESS_ISSUE"}),
        ("Address issue", None, {"ADDRESS_ISSUE", "Address issue"}),
        ("BAD_ADDR", ReasonReading.ADDRESS_ISSUE, {"ADDRESS_ISSUE", "BAD_ADDR"}),
        ("gibberish", ReasonReading.UNKNOWN, {"UNKNOWN", "gibberish"}),
    ],
)
async def test_the_reason_filter_finds_what_the_code_was_read_as(db, raw, understood, listed):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        await tx.execute("UPDATE ndr_event SET reason_code = $1", raw)
        lease = await CONVERSATIONS.try_acquire_lease(tx, conv.id, "worker", 60)
        await CONVERSATIONS.commit_fenced(
            tx, conv.id, lease, ConversationChanges(understood_reason=understood)
        )
        assert (await CONVERSATIONS.get(tx, conv.id)).understood_reason is understood
        found = set()
        for value in ("ADDRESS_ISSUE", "COD_NOT_READY", "UNKNOWN", raw):
            where = ConversationFilter(reason_code=value)
            if await CONVERSATIONS.list_page(tx, where, after=None, limit=10):
                found.add(value)
    assert found == listed


async def test_any_preferred_language_is_kept_and_a_missing_one_replaces_nothing(db):
    async with db.tx() as tx:
        for given, kept in (("Hindi", "Hindi"), ("", "Hindi"), (None, "Hindi"), ("python", "python")):
            contact = await CONTACTS.upsert(tx, TENANT, "9876500001", "Asha", given)
            assert contact.preferred_language == kept


async def test_write_lifecycle_and_recovery_query(db):
    conv = await seed_conversation(db)
    async with db.tx() as tx:
        write = await WRITES.insert(tx, new_write(conv.id))
        assert await WRITES.unsettled_without_job(tx) == []  # fresh and no retry time
        assert [w.id for w in await WRITES.unsettled_without_job(tx, idle_s=-1)] == [write.id]
        sent = await WRITES.mark_sent(tx, write.id)
        assert (sent.status, sent.attempts) == (WriteStatus.SENT, 1) and sent.first_attempt_at
        assert await WRITES.schedule_retry(tx, write.id, now(), 1)
        assert [w.id for w in await WRITES.unsettled_without_job(tx)] == [write.id]
        await JOBS.insert(tx, job(JobKind.WRITE_RETRY, write_id=write.id))
        assert await WRITES.unsettled_without_job(tx) == []
        assert [w.id for w in await WRITES.lock_for_shipment(tx, TENANT, "AWB1")] == [write.id]
        assert await WRITES.settle(tx, write.id, WriteStatus.CONFIRMED, replayed=True)
        assert not await WRITES.settle(tx, write.id, WriteStatus.FAILED)
        assert await WRITES.mark_sent(tx, write.id) is None
        final = await WRITES.get(tx, write.id)
        assert final.replayed and final.next_retry_at is None and final.payload.reveal(CRYPTO) == "{}"
        with pytest.raises(ValueError):
            await WRITES.settle(tx, write.id, WriteStatus.PENDING)


async def test_access_cache_and_heartbeat_repositories(db):
    brands, users, sessions = BrandRepo(), UserRepo(), SessionRepo()
    pins, beats = PincodeCacheRepo(), HeartbeatRepo()
    async with db.tx() as tx:
        assert await brands.get(tx, "BrandA") is None
        await brands.upsert(
            tx,
            brand="_default",
            tone="neutral",
            languages=["en"],
            allowed_actions=["reattempt"],
            ops_contact="+91-00000-00000 (demo)",
            updated_by=None,
        )
        assert (await brands.get(tx, "BrandA")).brand == "_default"
        assert [b.brand for b in await brands.list_all(tx)] == ["_default"]

        user_id = await users.upsert(tx, "Lead", "h", "ops_lead")
        assert (await users.by_username(tx, "LEAD")).id == user_id == (await users.get(tx, user_id)).id
        await sessions.create_ops(tx, b"t1", user_id, now() + timedelta(hours=1))
        assert (await sessions.ops_user_for(tx, b"t1", now())).role == "ops_lead"
        assert await sessions.ops_user_for(tx, b"t1", now() + timedelta(hours=2)) is None
        await sessions.create_customer(tx, b"c1", TENANT, b"ph", now() + timedelta(hours=1))
        assert (await sessions.customer_for(tx, b"c1", now())).phone_hash == b"ph"
        await sessions.delete_customer(tx, b"c1")
        assert await sessions.customer_for(tx, b"c1", now()) is None
        assert await sessions.delete_expired(tx, now() + timedelta(hours=2)) == 1
        await sessions.delete_ops(tx, b"t1")

        assert await pins.get(tx, "t-a", "411021") is None
        await pins.put(tx, "t-a", "411021", True, False)
        await pins.put(tx, "t-a", "411021", True, True)
        assert (await pins.get(tx, "t-a", "411021")).serviceable
        assert await pins.get(tx, "t-b", "411021") is None  # per tenant
        await pins.put(tx, "t-b", "411021", True, False)
        assert not (await pins.get(tx, "t-b", "411021")).serviceable
        assert (await pins.get(tx, "t-a", "411021")).serviceable
        assert await pins.get(tx, "t-a", "411021", max_age=timedelta(0)) is None
        assert await pins.prune(tx, older_than_hours=1) == 0

        assert await beats.age_s(tx, "worker") is None
        await beats.beat(tx, "worker:h:1", "worker", now())
        await beats.beat(tx, "worker:h:1", "worker", now())
        assert await beats.age_s(tx, "worker") == 0


async def test_migration_0002_prices_the_calls_already_recorded(make_database, tmp_path):
    first, second = [path for _, path in migration_files()][:2]
    url = await asyncio.to_thread(make_database)
    connection = await connect_dedicated(url)
    try:
        shutil.copy(first, tmp_path)
        await migrate(connection, tmp_path)
        # today's code writes the seed row (0006, 0007)
        await connection.execute(
            "ALTER TABLE ndr_event ALTER COLUMN ndr_seq DROP NOT NULL, ADD COLUMN feed_sweep_id int"
        )
        database = await Database.connect(url)
        try:
            conv = await seed_conversation(database)
        finally:
            await database.close()
        flash = '{"model": "deepseek-flash", "input": 1000, "output": 200, "cache_hit": 600}'
        for units in (flash, '{"model": "other"}'):
            await connection.execute(
                "INSERT INTO cost_record (conversation_id, component, units) "
                "VALUES ($1,'llm',$2::text::jsonb)",
                conv.id,
                units,
            )
        shutil.copy(second, tmp_path)
        assert await migrate(connection, tmp_path) == ["0002"]
        rows = await connection.fetch("SELECT cost_usd_low, cost_usd_high FROM cost_record ORDER BY id")
    finally:
        await connection.close()
    # the same figures the pricing module gives for these tokens
    expected = MODELS["deepseek-flash"].pricing.cost(Usage(1000, 200, 600))
    assert [tuple(r) for r in rows] == [(expected.low, expected.high), (None, None)]
