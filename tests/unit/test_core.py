import asyncio
import hashlib
from datetime import UTC, date, datetime

import pytest
from pydantic import SecretStr

from app.core.clock import SystemClock, today_ist
from app.core.deadline import Deadline
from app.core.errors import AppError
from app.core.ids import new_ulid, tenant_ref_for


def test_deadline(clock):
    deadline = Deadline.after(clock, 10)
    assert deadline.remaining() == 10
    assert deadline.cap(3) == 3 and deadline.cap(30) == 10
    assert deadline.fits(9.9) and not deadline.fits(10)
    assert not deadline.expired()
    clock.advance(12)
    assert deadline.expired()
    assert deadline.remaining() == 0 and deadline.cap(3) == 0


def test_today_ist_is_ahead_of_utc_late_in_the_evening(clock):
    clock.advance((datetime(2026, 12, 24, 19, 0, tzinfo=UTC) - clock.now()).total_seconds())
    assert today_ist(clock) == date(2026, 12, 25)


def test_system_clock_is_utc_aware():
    clock = SystemClock()
    assert clock.now().tzinfo is not None
    before = clock.monotonic()
    asyncio.run(clock.sleep(0))
    assert clock.monotonic() >= before


def test_ids():
    ids = [new_ulid() for _ in range(100)]
    assert len(set(ids)) == 100 and all(len(i) == 26 for i in ids)
    assert tenant_ref_for(SecretStr("demo-key")) == hashlib.sha256(b"demo-key").hexdigest()[:8]


def test_error_envelope():
    class Nope(AppError):
        code = "NOPE"
        http_status = 409

    assert Nope("no").to_envelope() == {"error": {"code": "NOPE", "message": "no"}}
    assert Nope("no", awb="X1").to_envelope()["error"]["fields"] == {"awb": "X1"}
    with pytest.raises(AppError):
        raise Nope("no")
