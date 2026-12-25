"""What Write-back hands back to its callers (LLD 08 section 1).

In core, not in app.writeback, so that the pure decision code (``decide_after_write``) can read them.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.core.enums import Action, WriteStatus

RefusalReason = Literal["ALREADY_BOOKED", "AFTER_RTO", "DUPLICATE", "NOT_ALLOWED", "REATTEMPT_PENDING"]


@dataclass(frozen=True)
class WriteHandle:
    write_id: str
    action: Action
    idempotency_key: str
    status: WriteStatus
    reused: bool  # L5: the same payload was requested before; nothing was added


@dataclass(frozen=True)
class Refused:
    reason: RefusalReason


@dataclass(frozen=True)
class Confirmed:
    replayed: bool = False


@dataclass(frozen=True)
class Reconciled:
    pass


@dataclass(frozen=True)
class Rejected:
    code: str


@dataclass(frozen=True)
class Pending:
    next_retry_at: datetime | None  # None: no background retry (eval)


@dataclass(frozen=True)
class Failed:
    pass


WriteResult = Confirmed | Reconciled | Rejected | Pending | Failed
