"""Pincode rules and the serviceability check (LLD 07 §3.3).

Everything is pure except ``check_pincode``, which takes the TMS client, the cache and the
database as arguments. Only the TMS error types are imported at run time.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from app.tms.errors import (
    TmsDeadline,
    TmsNotFound,
    TmsProtocolError,
    TmsRateLimited,
    TmsUnavailable,
)

if TYPE_CHECKING:
    from app.core.deadline import Deadline
    from app.db.pool import Database
    from app.db.repos.ops import PincodeCacheRepo
    from app.tms.client import TmsClient

PincodeFormat = Literal["ok", "too_short", "too_long", "leading_zero", "not_digits"]

# Devanagari and Tamil digits to ASCII. One character for one, so text offsets do not move.
_INDIC_DIGITS = {
    code: str(unicodedata.digit(chr(code))) for start in (0x0966, 0x0BE6) for code in range(start, start + 10)
}


def normalise_digits(text: str) -> str:
    return text.translate(_INDIC_DIGITS)


def pincode_format(raw: str) -> tuple[str | None, PincodeFormat]:
    """``(digits, "ok")`` for a well-formed pincode, else ``(digits or None, reason)``."""
    digits = re.sub(r"[\s\-]", "", normalise_digits(raw))
    if not re.fullmatch(r"[0-9]+", digits):
        return None, "not_digits"
    if len(digits) < 6:
        return digits, "too_short"
    if len(digits) > 6:
        return digits, "too_long"
    if digits[0] == "0":
        return digits, "leading_zero"
    return digits, "ok"


@dataclass(frozen=True)
class BadFormat:
    reason: Literal["too_short", "too_long", "leading_zero", "not_digits", "unknown"]


@dataclass(frozen=True)
class Serviceable:
    pincode: str = field(repr=False)


@dataclass(frozen=True)
class NotServiceable:
    pincode: str = field(repr=False)


@dataclass(frozen=True)
class CheckUnavailable:
    pass


PincodeResult = BadFormat | Serviceable | NotServiceable | CheckUnavailable


def _result(pincode: str, valid: bool, serviceable: bool) -> PincodeResult:
    if not valid:
        return BadFormat("unknown")
    return Serviceable(pincode) if serviceable else NotServiceable(pincode)


async def check_pincode(
    raw: str,
    *,
    tenant_ref: str,
    tms: "TmsClient",
    cache: "PincodeCacheRepo",
    db: "Database",
    deadline: "Deadline",
) -> PincodeResult:
    """A badly formed pincode is never sent to the TMS. Answers are cached for 24 h per tenant.

    TmsAuthError and TmsClientError are not caught: they are our fault, not the customer's.
    """
    pincode, reason = pincode_format(raw)
    if reason != "ok":
        return BadFormat(reason)
    async with db.tx() as tx:  # closed before the TMS call
        hit = await cache.get(tx, tenant_ref, pincode)
    if hit is not None:
        return _result(pincode, hit.valid, hit.serviceable)
    try:
        info = await tms.check_pincode(pincode, deadline=deadline)
    except TmsNotFound:
        return BadFormat("unknown")
    except (TmsUnavailable, TmsDeadline, TmsRateLimited, TmsProtocolError):
        return CheckUnavailable()
    async with db.tx() as tx:
        await cache.put(tx, tenant_ref, pincode, info.valid, info.serviceable)
    return _result(pincode, info.valid, info.serviceable)
