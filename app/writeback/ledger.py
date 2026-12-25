"""Ledger rules L1, L2, L3, L5 and L6 (LLD 08 section 3.1), pure over the shipment's rows.

L4 (opt-out only after RTO is final) is the order of the STOP plan, not a ledger rule.
"""

from collections.abc import Sequence

from app.core.enums import Action, WriteStatus
from app.core.records import WriteRow
from app.core.writes import Refused

RTO_CONFIRMED = "RTO_CONFIRMED"
APPLIED = (WriteStatus.CONFIRMED, WriteStatus.RECONCILED)
UNSETTLED = (WriteStatus.PENDING, WriteStatus.SENT)
ACTIVE = (*UNSETTLED, *APPLIED)  # as in the L1 index


def after_rto(rows: Sequence[WriteRow], shipment_status: str | None) -> bool:
    """True once an RTO is known for the shipment (L3, SD-19)."""
    return shipment_status == RTO_CONFIRMED or any(
        r.action == Action.RTO and r.status in APPLIED for r in rows
    )


def reattempt_pending(rows: Sequence[WriteRow]) -> bool:
    """A re-attempt of the shipment is requested but not yet settled. A booked one does not count."""
    return any(r.action == Action.REATTEMPT and r.status in UNSETTLED for r in rows)


def evaluate(
    rows: Sequence[WriteRow],
    *,
    ndr_id: str,
    action: Action,
    payload_hash: str,
    shipment_status: str | None,
    source: str = "agent",
) -> Refused | WriteRow | None:
    """``rows``: every write of the shipment. Refused, the row to reuse, or None: add a new row."""
    if action != Action.OPT_OUT and after_rto(rows, shipment_status):
        return Refused("AFTER_RTO")
    if action == Action.RTO and source == "human" and reattempt_pending(rows):  # L6, SD-53
        return Refused("REATTEMPT_PENDING")
    same = [r for r in rows if r.ndr_id == ndr_id and r.action == action and r.status in ACTIVE]
    booked = [r for r in same if r.status in APPLIED]
    if action == Action.REATTEMPT and booked:  # L2: a booking is final
        return booked[0] if booked[0].payload_hash == payload_hash else Refused("ALREADY_BOOKED")
    if not same:
        return None
    return same[0] if same[0].payload_hash == payload_hash else Refused("DUPLICATE")
