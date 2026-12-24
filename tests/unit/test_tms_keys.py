"""MemoryRateLimiter, the eval key store and the client factory (LLD 02 sections 3.2 and 3.7)."""

import random
from datetime import timedelta

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Priority
from app.core.errors import ConfigError
from app.core.ids import tenant_ref_for
from app.tms.client import TmsClientFactory, make_http_client
from app.tms.errors import EvalSessionExpired
from app.tms.eval_keys import EvalKeyStore
from app.tms.limiter import Admitted, DeadlineExceeded, MemoryRateLimiter
from app.tms.models import KeyRef

CEILINGS = {Priority.P0: 27, Priority.P1: 20, Priority.P2: 12, Priority.P3: 8}
KEY = KeyRef("eval", "eval:aaaa", "aaaa", SecretStr("fake-grader-key"))


@pytest.fixture
def limiter(clock) -> MemoryRateLimiter:
    return MemoryRateLimiter(clock, CEILINGS, rng=random.Random(1))


@pytest.fixture
def store(clock) -> EvalKeyStore:
    master = SecretStr("MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")  # test-only value
    return EvalKeyStore(Crypto(master), clock, CEILINGS)


async def admit_until_full(limiter, clock, cls) -> int:
    count = 0
    while isinstance(await limiter.admit(KEY, cls, Deadline.after(clock, 1)), Admitted):
        count += 1
    return count


async def test_ceilings_apply_to_the_total_of_the_minute(limiter, clock):
    assert await admit_until_full(limiter, clock, Priority.P3) == 8
    assert await admit_until_full(limiter, clock, Priority.P2) == 4
    assert await admit_until_full(limiter, clock, Priority.P1) == 8
    assert await admit_until_full(limiter, clock, Priority.P0) == 7


async def test_waits_for_the_next_minute_with_jitter(limiter, clock):
    clock.advance(10)
    await admit_until_full(limiter, clock, Priority.P0)
    result = await limiter.admit(KEY, Priority.P0, Deadline.after(clock, 60))
    assert isinstance(result, Admitted) and result.used == 1
    assert len(clock.sleeps) == 1 and 50 <= clock.sleeps[0] <= 50.25


async def test_never_sleeps_past_the_deadline(limiter, clock):
    await admit_until_full(limiter, clock, Priority.P0)
    result = await limiter.admit(KEY, Priority.P0, Deadline.after(clock, 30))
    assert isinstance(result, DeadlineExceeded) and result.would_wait_s >= 60
    assert clock.sleeps == []


async def test_block_is_honoured_and_only_moves_later(limiter, clock):
    await limiter.block(KEY, 30)
    await limiter.block(KEY, 5)
    assert isinstance(await limiter.admit(KEY, Priority.P0, Deadline.after(clock, 20)), DeadlineExceeded)
    assert isinstance(await limiter.admit(KEY, Priority.P0, Deadline.after(clock, 35)), Admitted)
    assert 30 <= sum(clock.sleeps) <= 30.25  # not held on to the next minute


def test_conversations_with_the_same_key_share_ref_and_bucket(store):
    first = store.register("c1", SecretStr("fake-key-a"))
    second = store.register("c2", SecretStr("fake-key-a"))
    other = store.register("c3", SecretStr("fake-key-b"))
    assert first is second and store.limiter_for("c1") is store.limiter_for("c2")
    assert other is not first and store.limiter_for("c3") is not store.limiter_for("c1")
    assert first.label == f"eval:{tenant_ref_for(SecretStr('fake-key-a'))}"
    assert "fake-key-a" not in repr(first) + repr(store) + repr(vars(store))


def test_release_and_idle_sweep(store, clock):
    store.register("c1", SecretStr("fake-key-a"))
    store.register("c2", SecretStr("fake-key-a"))
    bucket = store.limiter_for("c1")
    store.release("c1")
    store.release("unknown")
    assert store.get("c1") is None and store.get("c2") is not None
    store.release("c2")
    assert not store._keys  # the secret is gone
    store.register("c3", SecretStr("fake-key-a"))
    assert store.limiter_for("c3") is bucket  # the count of this minute is kept
    store.register("c4", SecretStr("fake-key-b"))
    clock.advance(23 * 3600)
    store.get("c4")  # use keeps it alive
    clock.advance(3600)
    assert store.sweep_idle(clock.now(), timedelta(hours=24)) == 1
    assert store.get("c3") is None and store.get("c4") is not None
    assert len(store._limiters) == 1


async def test_factory(store, clock):
    settings = Settings(tms_api_key=SecretStr("fake-own-key"), _env_file=None)
    async with make_http_client("http://tms.invalid") as http:
        factory = TmsClientFactory(settings, http, None, clock, store)
        own = factory.own()
        assert own.key.label == f"own:{tenant_ref_for(SecretStr('fake-own-key'))}"
        with pytest.raises(EvalSessionExpired) as caught:
            factory.for_eval("c1")
        assert (caught.value.code, caught.value.http_status) == ("EVAL_SESSION_EXPIRED", 409)
        store.register("c1", SecretStr("fake-grader-key"))
        assert factory.for_eval("c1").key.kind == "eval"
        with pytest.raises(EvalSessionExpired):
            TmsClientFactory(settings, http, None, clock).for_eval("c1")
        with pytest.raises(ConfigError):
            TmsClientFactory(Settings(_env_file=None), http, None, clock).own()
