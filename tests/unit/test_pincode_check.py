"""``check_pincode``: format first, then the cache, then the TMS (LLD 07 section 3.3)."""

from contextlib import asynccontextmanager

import pytest

from app.core.deadline import Deadline
from app.db.repos.ops import PincodeHit
from app.domain.pincode import (
    BadFormat,
    CheckUnavailable,
    NotServiceable,
    Serviceable,
    check_pincode,
)
from app.tms.errors import (
    TmsAuthError,
    TmsDeadline,
    TmsNotFound,
    TmsProtocolError,
    TmsRateLimited,
    TmsUnavailable,
)
from app.tms.models import PincodeInfo


class Tms:
    def __init__(self, answer=None) -> None:
        self.answer, self.calls = answer, []

    async def check_pincode(self, pincode, *, deadline):
        self.calls.append(pincode)
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer is None:
            pytest.fail("the TMS must not be called")
        return PincodeInfo(pincode=pincode, valid=self.answer[0], serviceable=self.answer[1])


class Cache:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], PincodeHit] = {}

    async def get(self, tx, tenant_ref, pincode):
        return self.rows.get((tenant_ref, pincode))

    async def put(self, tx, tenant_ref, pincode, valid, serviceable):
        self.rows[(tenant_ref, pincode)] = PincodeHit(pincode, valid, serviceable)


class Db:
    @asynccontextmanager
    async def tx(self):
        yield None


@pytest.fixture
def run(clock):
    async def call(raw, tms, cache, tenant_ref="t-own"):
        return await check_pincode(
            raw, tenant_ref=tenant_ref, tms=tms, cache=cache, db=Db(), deadline=Deadline.after(clock, 5)
        )

    return call


@pytest.mark.parametrize(
    ("raw", "reason"),
    [("41102", "too_short"), ("4110211", "too_long"), ("011021", "leading_zero"), ("abc", "not_digits")],
)
async def test_a_bad_format_never_reaches_the_tms(run, raw, reason):
    tms = Tms()
    assert await run(raw, tms, Cache()) == BadFormat(reason)
    assert tms.calls == []


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ((True, True), Serviceable("411021")),
        ((True, False), NotServiceable("411021")),
        ((False, False), BadFormat("unknown")),
    ],
)
async def test_answers_are_mapped_and_cached(run, answer, expected):
    tms, cache = Tms(answer), Cache()
    assert await run("४११ ०२१", tms, cache) == expected
    assert await run("411021", tms, cache) == expected
    assert tms.calls == ["411021"]


async def test_the_cache_is_per_tenant(run):  # domain-1: serviceability may differ between keys
    cache = Cache()
    assert await run("411021", Tms((True, True)), cache, tenant_ref="t-a") == Serviceable("411021")
    other = Tms((True, False))
    assert await run("411021", other, cache, tenant_ref="t-b") == NotServiceable("411021")
    assert other.calls == ["411021"]
    assert await run("411021", Tms(), cache, tenant_ref="t-a") == Serviceable("411021")


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (TmsNotFound("x"), BadFormat("unknown")),
        (TmsUnavailable("x"), CheckUnavailable()),
        (TmsDeadline("x"), CheckUnavailable()),
        (TmsRateLimited(5), CheckUnavailable()),
        (TmsProtocolError("x"), CheckUnavailable()),
    ],
)
async def test_failures_are_not_cached(run, failure, expected):
    cache = Cache()
    assert await run("411021", Tms(failure), cache) == expected
    assert cache.rows == {}


async def test_an_auth_error_propagates(run):
    with pytest.raises(TmsAuthError):
        await run("411021", Tms(TmsAuthError("x")), Cache())
