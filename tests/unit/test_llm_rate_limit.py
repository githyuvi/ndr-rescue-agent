"""The requests-per-minute limit, the Retry-After wait and the harness budget (LLD 06 §3.5)."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace

import httpx
import openai
import pytest

from app.config import Settings
from app.core.deadline import Deadline
from app.llm.client import LlmClient
from app.llm.rate_limit import RateLimited, RateLimiter
from app.llm.registry import DEEPSEEK_FLASH, SARVAM_105B
from app.llm.types import ProviderError, ProviderResult
from app.understanding.gateway import LlmGateway
from app.understanding.masker import KnownPII, Masker
from app.understanding.schema import GatewayError, UnderstandInput
from eval_harness.simulated.__main__ import Budget
from tests.unit.test_llm_gateway import GOOD, REF, FakeProvider, FakeRecorder

KNOWN = KnownPII(("Asha",), "9876500001", "12 MG Road", "Pune", "411001")


class FakeTime:
    """A manual monotonic clock and a sleep that moves it, so that no test waits."""

    def __init__(self) -> None:
        self.now, self.sleeps = 100.0, []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


def limiter(fake_time: FakeTime, per_minute: int) -> RateLimiter:
    return RateLimiter(per_minute, monotonic=fake_time.monotonic, sleep=fake_time.sleep)


def test_sarvam_is_limited_to_60_a_minute_and_nothing_is_invented_for_the_others():
    assert SARVAM_105B.limits.requests_per_minute == 60
    assert DEEPSEEK_FLASH.limits.requests_per_minute is None


async def test_calls_inside_the_limit_do_not_wait(fake_time):
    lim = limiter(fake_time, 3)
    for _ in range(3):
        await lim.acquire(1.0)
    assert fake_time.sleeps == []


async def test_calls_beyond_the_limit_wait_for_the_window(fake_time):
    lim = limiter(fake_time, 2)
    for _ in range(2):
        await lim.acquire(100.0)
    await lim.acquire(100.0)  # the third, at once: a minute after the first
    assert fake_time.sleeps == [60.0]
    await lim.acquire(100.0)  # the fourth: the window already holds the second and the third
    assert fake_time.sleeps == [60.0]


async def test_never_more_than_the_limit_in_any_minute(fake_time):
    lim = limiter(fake_time, 5)
    starts = []
    for _ in range(23):
        await lim.acquire(1000.0)
        starts.append(fake_time.now)
    assert all(starts[i + 5] - starts[i] >= 60.0 for i in range(len(starts) - 5))


async def test_a_wait_past_the_deadline_fails_at_once_and_takes_no_slot(fake_time):
    lim = limiter(fake_time, 1)
    await lim.acquire(1.0)
    with pytest.raises(RateLimited):
        await lim.acquire(8.0)  # the slot is 60 s away
    assert fake_time.sleeps == []
    fake_time.now += 60.0
    await lim.acquire(0.0)  # the refused call left nothing behind
    assert fake_time.sleeps == []


async def test_concurrent_callers_each_get_their_own_slot():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    now = 0.0
    lim = RateLimiter(1, monotonic=lambda: now, sleep=sleep)
    await asyncio.gather(*(lim.acquire(1000.0) for _ in range(3)))
    assert sorted(waits) == [60.0, 120.0]


class FakeCompletion:
    def connect(self, key):
        return object()

    async def send(self, client, **kwargs):
        raise AssertionError("not reached")


async def test_the_client_fails_with_a_timeout_when_the_slot_is_too_far(fake_time):
    spec = replace(DEEPSEEK_FLASH, completion=FakeCompletion())
    client = LlmClient(spec, "key", client=object(), limiter=limiter(fake_time, 1))  # type: ignore[arg-type]
    await client._limiter.acquire(0.0)
    with pytest.raises(ProviderError) as caught:
        await client.complete_json(system="s", user="u", schema={}, timeout_s=8.0)
    assert caught.value.kind == "timeout"


def test_the_limit_comes_from_the_models_limits():
    spec = replace(SARVAM_105B, completion=FakeCompletion())
    assert LlmClient(spec, "key")._limiter is not None  # type: ignore[arg-type]
    plain = replace(DEEPSEEK_FLASH, completion=FakeCompletion())
    assert LlmClient(plain, "key")._limiter is None  # type: ignore[arg-type]


def _rate_limit_error(retry_after: str | None) -> openai.RateLimitError:
    headers = {} if retry_after is None else {"retry-after": retry_after}
    response = httpx.Response(429, headers=headers, request=httpx.Request("POST", "https://x.test"))
    return openai.RateLimitError("slow down", response=response, body=None)


class RaisingCompletion(FakeCompletion):
    def __init__(self, exc: Exception) -> None:
        self.exc = exc

    async def send(self, client, **kwargs):
        raise self.exc


@pytest.mark.parametrize(
    ("header", "expected"),
    [("7", 7.0), ("1.5", 1.5), (None, None), ("Wed, 21 Oct 2026 07:28:00 GMT", None), ("-3", None)],
)
async def test_a_429_carries_its_retry_after(header, expected):
    spec = replace(SARVAM_105B, completion=RaisingCompletion(_rate_limit_error(header)))
    client = LlmClient(spec, "key", client=object())  # type: ignore[arg-type]
    with pytest.raises(ProviderError) as caught:
        await client.complete_json(system="s", user="u", schema={}, timeout_s=8.0)
    assert caught.value.kind == "transient"
    assert caught.value.retry_after_s == expected


@asynccontextmanager
async def _tx():
    yield object()


class _Db:
    tx = staticmethod(_tx)


async def _understand(clock, provider, seconds: float):
    gateway = LlmGateway(provider, FakeRecorder(), _Db(), clock, Settings(_env_file=None))
    inp = UnderstandInput(
        message=Masker().mask("kal shaam", KNOWN)[0], recent_turns=(), flow="reschedule", state="OPENED",
        expecting=("day",),
    )  # fmt: skip
    return await gateway.understand(inp, conversation=REF, deadline=Deadline.after(clock, seconds))


@pytest.fixture
def slept(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    return waits


def _ok() -> ProviderResult:
    return ProviderResult(json.dumps(GOOD), "m", 100, 20, 0, 12, "r")


async def test_retry_after_is_waited_before_the_retry(clock, slept):
    provider = FakeProvider(ProviderError("transient", retry_after_s=4.0), _ok())
    out = await _understand(clock, provider, 30.0)
    assert not isinstance(out, GatewayError)
    assert slept == [4.0]
    assert len(provider.calls) == 2


async def test_retry_after_past_the_deadline_is_not_waited(clock, slept):
    provider = FakeProvider(ProviderError("transient", retry_after_s=40.0), _ok())
    out = await _understand(clock, provider, 30.0)
    assert not isinstance(out, GatewayError)  # retried at once, as without the header
    assert slept == []
    assert len(provider.calls) == 2


async def test_no_retry_after_means_no_wait(clock, slept):
    provider = FakeProvider(ProviderError("transient"), _ok())
    await _understand(clock, provider, 30.0)
    assert slept == []


class Inner:
    name, model, spec = "p", "m", DEEPSEEK_FLASH

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)

    async def complete_json(self, **kwargs):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


async def _call(budget: Budget):
    return await budget.complete_json(system="s", user="u", schema={}, timeout_s=1.0)


async def test_refused_calls_do_not_use_up_the_budget():
    inner = Inner(*(ProviderError("transient") for _ in range(5)), _ok(), _ok())
    budget = Budget(inner, 2, reuse=False)
    for _ in range(5):
        with pytest.raises(ProviderError):
            await _call(budget)
    assert (budget.paid, budget.refused) == (0, 5)
    await _call(budget)
    await _call(budget)
    assert budget.paid == 2
    with pytest.raises(ProviderError) as caught:  # now the cap is spent
        await _call(budget)
    assert caught.value.kind == "misconfigured"


async def test_an_unusable_answer_is_paid_for():
    budget = Budget(Inner(ProviderError("truncated", usage=_ok())), 1, reuse=False)
    with pytest.raises(ProviderError):
        await _call(budget)
    assert (budget.paid, budget.refused) == (1, 0)
