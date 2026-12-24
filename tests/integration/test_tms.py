"""The TMS client and both limiters against PostgreSQL and the fake TMS over real HTTP.

Time is virtual and shared by the client, the fake and the database: a throwaway database gets its
own ``now()``, found first on the search path, so PgRateLimiter's real SQL reads the test's clock.
Nothing waits in real time.
"""

import asyncio
import random
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import AlertKind, Priority, ReasonCode, Slot
from app.db.pool import Database
from app.db.repos.ops import PincodeCacheRepo
from app.domain.pincode import BadFormat, NotServiceable, Serviceable, check_pincode
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory, iter_pages, make_http_client, recorder_alerts
from app.tms.errors import TmsAuthError, TmsError, TmsRejected, TmsTransient
from app.tms.eval_keys import EvalKeyStore
from app.tms.limiter import Admitted, DeadlineExceeded, PgRateLimiter
from app.tms.models import AddressBody, KeyRef, ReattemptBody, RtoBody

from .fake_tms import FakeTms

OWN = "fake-own-key-for-tests"
GRADER = "fake-grader-key-for-tests"
START = datetime(2026, 12, 24, 6, 0, 10, tzinfo=UTC)  # Thursday, 11:30 IST
CEILINGS = {Priority.P0: 27, Priority.P1: 20, Priority.P2: 12, Priority.P3: 8}
TEST_CLOCK_SQL = """
CREATE SCHEMA test_clock;
CREATE TABLE test_clock.t (at timestamptz NOT NULL);
CREATE FUNCTION test_clock.now() RETURNS timestamptz LANGUAGE sql STABLE AS 'SELECT at FROM test_clock.t';
"""


class VirtualClock:
    def __init__(self, connection: asyncpg.Connection) -> None:
        self._connection = connection
        self._now = START
        self._lock = asyncio.Lock()

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return (self._now - START).total_seconds()

    async def sleep(self, seconds: float) -> None:
        async with self._lock:
            self._now += timedelta(seconds=seconds)
            await self._connection.execute("UPDATE test_clock.t SET at = $1", self._now)


@pytest.fixture
async def clock(migrated_url):
    connection = await asyncpg.connect(migrated_url)
    await connection.execute(TEST_CLOCK_SQL)
    await connection.execute("INSERT INTO test_clock.t VALUES ($1)", START)
    name = await connection.fetchval("SELECT current_database()")
    await connection.execute(
        f'ALTER DATABASE "{name}" SET search_path = test_clock, public, pg_catalog'
    )  # new connections only
    try:
        yield VirtualClock(connection)
    finally:
        await connection.close()


@pytest.fixture
async def db(clock, migrated_url):
    database = await Database.connect(migrated_url)
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
async def fake(clock):
    server = FakeTms(clock, seed=5)
    server.add_tenant(OWN, shipments=120)
    server.add_tenant(GRADER)
    await server.start()
    try:
        yield server
    finally:
        await server.stop()


@pytest.fixture
async def http(fake):
    async with make_http_client(fake.url) as client:
        yield client


@pytest.fixture
def eval_keys(clock) -> EvalKeyStore:
    master = SecretStr("MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")  # test-only value
    return EvalKeyStore(Crypto(master), clock, CEILINGS, rng=random.Random(2))


@pytest.fixture
def factory(http, db, clock, eval_keys) -> TmsClientFactory:
    settings = Settings(tms_api_key=SecretStr(OWN), _env_file=None)
    return TmsClientFactory(
        settings, http, db, clock, eval_keys, alerts=recorder_alerts(db, Recorder(settings))
    )


def soon(clock, seconds: float = 120) -> Deadline:
    return Deadline.after(clock, seconds)


def key(label: str = "own:test") -> KeyRef:
    return KeyRef("own", label, "test", SecretStr(OWN))


def body(day: str = "2026-12-26") -> ReattemptBody:
    return ReattemptBody(date=day, slot=Slot.MORNING, note="test")


async def used(db, label: str) -> list[int]:
    async with db.tx() as tx:
        rows = await tx.fetch(
            "SELECT used FROM rate_window WHERE key_label = $1 ORDER BY window_start", label
        )
    return [r["used"] for r in rows]


# The PostgreSQL limiter


async def test_40_concurrent_p2_admit_12_and_p0_continues_to_27(db, clock):
    limiter = PgRateLimiter(db, clock, CEILINGS)

    async def admit(cls):
        return await limiter.admit(key(), cls, Deadline.after(clock, 1))

    results = await asyncio.gather(*[admit(Priority.P2) for _ in range(40)])
    assert sum(isinstance(r, Admitted) for r in results) == 12
    assert sum(isinstance(r, DeadlineExceeded) for r in results) == 28
    results = await asyncio.gather(*[admit(Priority.P0) for _ in range(40)])
    assert sum(isinstance(r, Admitted) for r in results) == 15
    assert await used(db, "own:test") == [27]
    async with db.tx() as tx:
        by_class = await tx.fetchval("SELECT used_by_class FROM rate_window")
    assert by_class == [15, 0, 12, 0]

    await clock.sleep(50)  # the next minute resets
    assert isinstance(await admit(Priority.P2), Admitted)
    assert await used(db, "own:test") == [27, 1]


async def test_the_count_survives_a_new_limiter_object(db, clock):
    for _ in range(12):
        await PgRateLimiter(db, clock, CEILINGS).admit(key(), Priority.P2, soon(clock, 1))
    result = await PgRateLimiter(db, clock, CEILINGS).admit(key(), Priority.P2, soon(clock, 1))
    assert isinstance(result, DeadlineExceeded)


async def test_retry_after_is_shared_between_two_instances(db, clock, migrated_url):
    other = await Database.connect(migrated_url)  # as the second process would
    try:
        a = PgRateLimiter(db, clock, CEILINGS)
        b = PgRateLimiter(other, clock, CEILINGS)
        await a.block(key(), 30)
        await a.block(key(), 5)  # never earlier
        refused = await b.admit(key(), Priority.P0, Deadline.after(clock, 20))
        assert isinstance(refused, DeadlineExceeded) and 30 <= refused.would_wait_s <= 30.25
        assert clock.monotonic() == 0
        assert isinstance(await b.admit(key(), Priority.P0, Deadline.after(clock, 40)), Admitted)
        assert 30 <= clock.monotonic() <= 30.25
    finally:
        await other.close()


# The client against the fake


async def test_every_call_works_over_http(factory, fake, clock, db):
    tms = factory.own()
    pages = [p async for p in iter_pages(tms, "open", 1, priority=Priority.P1, deadline_per_page_s=60)]
    assert [len(p.data) for p in pages] == [50, 50, 20] and pages[-1].next_page is None

    awb = "FAKE000001"
    assert (await tms.find_ndr(awb, priority=Priority.P1, deadline=soon(clock))).status == "open"
    assert await tms.find_ndr("NOPE", priority=Priority.P1, deadline=soon(clock)) is None
    assert (await tms.get_shipment(awb, priority=Priority.P0, deadline=soon(clock))).status == "NDR"
    assert (await tms.check_pincode("411021", deadline=soon(clock))).serviceable

    address = AddressBody(line1="2, New Road", landmark="temple", city="Pune", pincode="411045")
    written = await tms.update_address(awb, address, idempotency_key="a", deadline=soon(clock))
    assert written.shipment.address.pincode == "411045"
    written = await tms.switch_prepaid(awb, idempotency_key="p", deadline=soon(clock))
    assert written.shipment.payment_mode == "PREPAID_PENDING"
    written = await tms.reattempt(awb, body(), idempotency_key="r", deadline=soon(clock))
    assert written.shipment.status == "REATTEMPT_SCHEDULED" and not written.replayed
    assert (await tms.find_ndr(awb, priority=Priority.P1, deadline=soon(clock))).status == "closed"
    closed = await tms.list_ndr("closed", 1, priority=Priority.P2, deadline=soon(clock))
    assert [n.awb for n in closed.data] == [awb]

    rto = await tms.rto(awb, RtoBody(reason="test"), idempotency_key="t", deadline=soon(clock))
    assert rto.shipment.status == "RTO_CONFIRMED" and rto.shipment.next_attempt is not None
    assert (await tms.opt_out(awb, idempotency_key="o", deadline=soon(clock))).shipment.opted_out
    with pytest.raises(TmsRejected) as caught:
        await tms.reattempt(awb, body(), idempotency_key="r2", deadline=soon(clock))
    assert caught.value.tms_code == "OPTED_OUT"
    with pytest.raises(TmsRejected) as caught:
        await tms.reattempt("FAKE000002", body("2026-12-27"), idempotency_key="x", deadline=soon(clock))
    assert caught.value.tms_code == "BAD_DATE"

    shipment = await tms.get_shipment(awb, priority=Priority.P0, deadline=soon(clock))
    assert [e.event for e in shipment.timeline][-2:] == ["RTO_CONFIRMED", "CUSTOMER_OPTED_OUT"]

    await tms.register_webhook("https://example.invalid/hook")
    created = await tms.create_test_ndr(ReasonCode.COD_NOT_READY, "ta", "Demo Customer")
    assert created.customer.preferred_language == "ta"
    assert fake.webhooks == ["https://example.invalid/hook"]


async def test_lost_response_then_replay(factory, fake, clock):
    tms = factory.own()
    fake.script.append("lost")
    with pytest.raises(TmsTransient):
        await tms.reattempt("FAKE000001", body(), idempotency_key="same", deadline=soon(clock))
    result = await tms.reattempt("FAKE000001", body(), idempotency_key="same", deadline=soon(clock))
    assert result.replayed and result.shipment.status == "REATTEMPT_SCHEDULED"
    assert fake.applied["FAKE000001", "reattempt"] == 1


async def test_a_429_from_the_tms_is_waited_out(factory, fake, clock, db):
    fake.script.append("429")
    await factory.own().get_shipment("FAKE000001", priority=Priority.P0, deadline=soon(clock))
    assert fake.statuses[429] == 1 and fake.statuses[200] == 1
    assert clock.monotonic() >= 50  # the fake asked for the rest of the minute


async def test_eval_keys_have_their_own_bucket(factory, eval_keys, fake, clock, db):
    eval_keys.register("c1", SecretStr(GRADER))
    tms = factory.for_eval("c1")
    await tms.get_shipment("FAKE000001", priority=Priority.P0, deadline=soon(clock))
    async with db.tx() as tx:
        assert await tx.fetchval("SELECT count(*) FROM rate_window") == 0


async def test_auth_and_schema_failures_raise_alerts(factory, fake, clock, db):
    del fake.tenants[OWN]
    with pytest.raises(TmsAuthError):
        await factory.own().get_shipment("FAKE000001", priority=Priority.P0, deadline=soon(clock))
    tenant = fake.add_tenant(OWN)
    del tenant.shipments["FAKE000001"]["timeline"]
    with pytest.raises(TmsError):
        await factory.own().get_shipment("FAKE000001", priority=Priority.P0, deadline=soon(clock))
    async with db.tx() as tx:
        kinds = {r["kind"] for r in await tx.fetch("SELECT kind FROM alert WHERE cleared_at IS NULL")}
    assert kinds == {AlertKind.TMS_AUTH_FAILED, AlertKind.TMS_SCHEMA_MISMATCH}


async def test_pincode_check_uses_the_real_cache(factory, fake, clock, db):
    tms, cache = factory.own(), PincodeCacheRepo()

    async def check(pin):
        return await check_pincode(pin, tms=tms, cache=cache, db=db, deadline=soon(clock))

    assert await check("41102") == BadFormat("too_short")
    assert fake.requests == []
    for _ in range(2):
        assert await check("411021") == Serviceable("411021")
        assert await check("999999") == NotServiceable("999999")
        assert await check("888888") == BadFormat("unknown")
    assert len(fake.requests) == 3


async def test_500_mixed_calls_at_15_percent_faults_stay_within_30_a_minute(factory, fake, clock, db):
    tms = factory.own()
    fake.error_rate, fake.lost_rate = 0.10, 0.05
    rng = random.Random(11)
    outcomes = {"ok": 0, "failed": 0}

    for i in range(500):
        awb = f"FAKE{rng.randrange(120):06d}"
        priority = rng.choice(list(Priority))
        deadline = soon(clock, 300)
        operation = rng.choice(["get", "list", "find", "pin", "reattempt", "prepaid"])
        try:
            if operation == "get":
                await tms.get_shipment(awb, priority=priority, deadline=deadline)
            elif operation == "list":
                await tms.list_ndr("open", rng.randrange(1, 3), priority=priority, deadline=deadline)
            elif operation == "find":
                await tms.find_ndr(awb, priority=priority, deadline=deadline)
            elif operation == "pin":
                await tms.check_pincode("411021", deadline=deadline)
            elif operation == "reattempt":
                day = (clock.now().date() + timedelta(days=1)).isoformat()
                if datetime.fromisoformat(day).weekday() == 6:
                    day = (clock.now().date() + timedelta(days=2)).isoformat()
                await tms.reattempt(awb, body(day), idempotency_key=f"r{i}", deadline=deadline)
            else:
                await tms.switch_prepaid(awb, idempotency_key=f"p{i}", deadline=deadline)
            outcomes["ok"] += 1
        except TmsError:
            outcomes["failed"] += 1

    assert sum(outcomes.values()) == 500 and outcomes["ok"] > 400
    assert fake.statuses[500] > 30 and fake.statuses["lost"] > 5  # the faults happened
    assert fake.statuses[429] == 0
    assert max(fake.per_minute.values()) <= 27 <= fake.limit == 30
    assert len(fake.requests) > 500  # retries were counted too
    async with db.tx() as tx:
        assert await tx.fetchval("SELECT max(used) FROM rate_window") <= 27
        assert await tx.fetchval("SELECT sum(used) FROM rate_window") == len(fake.requests)
