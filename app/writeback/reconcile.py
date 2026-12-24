"""Is a write visible in the shipment's state? (LLD 08 section 3.5)"""

from datetime import timedelta

from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Action, Priority
from app.core.records import WriteRow
from app.db.pool import Database
from app.db.repos.shipments import ShipmentRepo
from app.tms.client import TmsClient
from app.tms.errors import TmsError
from app.tms.models import Shipment
from app.writeback.keys import WriteBody
from app.writeback.reads import write_body

CLOCK_SLACK = timedelta(minutes=2)  # for "an event after our first attempt"


def visible(w: WriteRow, body: WriteBody, s: Shipment) -> bool:
    since = (w.first_attempt_at or w.created_at) - CLOCK_SLACK

    def happened(event: str) -> bool:
        return any(e.event == event and e.at >= since for e in s.timeline)

    match w.action:
        case Action.REATTEMPT:
            booked = s.next_attempt
            return (
                s.status == "REATTEMPT_SCHEDULED"
                and booked is not None
                and (booked.date, booked.slot) == (body.date, body.slot)
            )
        case Action.ADDRESS:  # line1 is masked in TMS responses
            return happened("ADDRESS_UPDATED") and s.address is not None and s.address.pincode == body.pincode
        case Action.PAYMENT_MODE:
            return s.payment_mode == "PREPAID_PENDING" or happened("PAYMENT_LINK_SENT")
        case Action.RTO:
            return s.status == "RTO_CONFIRMED"
        case Action.OPT_OUT:
            return s.opted_out is True


class Reconciler:
    def __init__(self, db: Database, crypto: Crypto, clock: Clock) -> None:
        self._db = db
        self._crypto = crypto
        self._clock = clock
        self._shipments = ShipmentRepo()

    async def check(
        self, w: WriteRow, *, tms: TmsClient, priority: Priority, deadline: Deadline
    ) -> bool | None:
        """True: the change is visible. False: it is not. None: the read failed."""
        try:
            shipment = await tms.get_shipment(w.awb, priority=priority, deadline=deadline)
        except TmsError:
            return None
        async with self._db.tx() as tx:
            await self._shipments.set_status(tx, w.tenant_ref, w.awb, shipment.status, self._clock.now())
        return visible(w, write_body(w, self._crypto), shipment)
