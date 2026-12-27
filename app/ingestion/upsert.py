"""Stores single feed records in the caller's transaction (LLD 03 §3.7).

A new NDR gets its shipment, contact, event, conversation and first_contact job together. A record
that cannot be used is parked, and never affects the others.
"""

import json
import logging
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, Literal

from app.config import Settings
from app.conversation.flows import initial_flow
from app.core.clock import Clock
from app.core.crypto import Crypto, normalise_phone
from app.core.enums import JobKind, Priority, Source, TimelineType
from app.core.ids import new_ulid
from app.core.records import NewConversation, NewJob, NewNdr, Sealed
from app.db.errors import ROW_REFUSED
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.ingestion import ParkedItemRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.db.tx import Tx
from app.domain.brands import BrandConfig, BrandService
from app.domain.reasons import known_reason, reason_label
from app.jobs.queue import JobQueue
from app.recorder.recorder import Recorder
from app.tms.models import BadItem, NdrItem

log = logging.getLogger(__name__)

FIRST_CONTACT_WITHIN = timedelta(minutes=30)
PRIORITY_NEW = Priority.P2
PRIORITY_BACKLOG = 4  # below every live job (LLD 04 §1.1)
FIRST_CONTACT_ATTEMPTS = 6
NDR_CLOSED_PRIORITY = 3


class UnusableRecord(Exception):
    """``args[0]`` is the path of the bad field, or 'store_failed'. Never a value."""


def payload_of(item: BadItem | NdrItem) -> Any:
    return item.raw if isinstance(item, BadItem) else item.model_dump(mode="json")


class NdrUpserter:
    def __init__(
        self,
        *,
        crypto: Crypto,
        recorder: Recorder,
        queue: JobQueue,
        clock: Clock,
        brands: BrandService,
        settings: Settings,
    ) -> None:
        self._crypto = crypto
        self._recorder = recorder
        self._queue = queue
        self._clock = clock
        self._brands = brands
        self._settings = settings
        self._contacts = ContactRepo(crypto)
        self._shipments = ShipmentRepo()
        self._ndrs = NdrRepo()
        self._conversations = ConversationRepo()
        self._parked = ParkedItemRepo(crypto)

    async def brands_for(self, items: Iterable[NdrItem | BadItem]) -> dict[str, BrandConfig]:
        """Read before the transaction: the brand service opens its own."""
        names = {item.brand for item in items if isinstance(item, NdrItem)}
        return {name: await self._brands.get(name) for name in names}

    async def insert(
        self,
        tx: Tx,
        tenant_ref: str,
        item: NdrItem,
        *,
        mark: int,
        is_new: bool,
        status: Literal["open", "closed"],
        brand: BrandConfig,
        at: datetime,
    ) -> bool:
        """True when stored, False when it existed (it only gets its mark). Raises UnusableRecord when
        the values cannot be stored; nothing of the record is left behind then."""
        reason = "customer.phone"
        try:
            normalise_phone(item.customer.phone)
            reason = "store_failed"
            async with tx.savepoint():
                return await self._insert(tx, tenant_ref, item, mark, is_new, status, brand, at)
        except (ValueError, OverflowError, *ROW_REFUSED):  # the values, not the database, are at fault
            raise UnusableRecord(reason) from None

    async def park(
        self, tx: Tx, tenant_ref: str, item: BadItem | NdrItem, *, reason: str, at: datetime
    ) -> None:
        if await self._parked.park(
            tx, tenant_ref, item.ndr_id, reason=reason, payload=payload_of(item), at=at
        ):
            log.warning("ingestion.item_parked", extra={"ndr_id": item.ndr_id, "code": reason})

    async def mark_closed(self, tx: Tx, tenant_ref: str, ndr_id: str, at: datetime) -> bool:
        """Closes the NDR and queues ndr_closed for its conversation. True when it was open."""
        if not await self._ndrs.mark_closed(tx, tenant_ref, ndr_id, at):
            return False
        conversation = await self._conversations.get_active_for_ndr(tx, tenant_ref, ndr_id)
        if conversation is not None:
            await self._queue.enqueue(
                tx,
                NewJob(
                    kind=JobKind.NDR_CLOSED,
                    priority=NDR_CLOSED_PRIORITY,
                    due_at=self._clock.now(),
                    conversation_id=conversation.id,
                    dedupe_key=f"ndr_closed:{conversation.id}",
                ),
            )
        return True

    async def _insert(
        self,
        tx: Tx,
        tenant_ref: str,
        item: NdrItem,
        mark: int,
        is_new: bool,
        status: Literal["open", "closed"],
        brand: BrandConfig,
        at: datetime,
    ) -> bool:
        contact = await self._contacts.upsert(
            tx, tenant_ref, item.customer.phone, item.customer.name, item.customer.preferred_language
        )
        await self._shipments.ensure(tx, tenant_ref, item.awb)
        deadline = item.attempted_at + FIRST_CONTACT_WITHIN
        address = {"line1": item.address.line1, "city": item.address.city, "pincode": item.address.pincode}
        first_seen = await self._ndrs.upsert(
            tx,
            NewNdr(
                tenant_ref=tenant_ref,
                ndr_id=item.ndr_id,
                awb=item.awb,
                brand=item.brand,
                reason_code=item.reason_code,
                courier_remark=item.courier_remark,
                attempt_no=item.attempt_no,
                attempted_at=item.attempted_at,
                payment_mode=item.payment_mode,
                cod_amount=item.cod_amount,
                contact_id=contact.id,
                address=Sealed(blob=self._crypto.seal(json.dumps(address, ensure_ascii=False))),
                items=[line.model_dump() for line in item.items],
                first_contact_deadline=deadline,
                is_new=is_new,
                tms_status=status,
            ),
            mark=mark,
            at=at,
        )
        if not first_seen:
            return False
        await self._recorder.timeline(
            tx,
            tenant_ref=tenant_ref,
            awb=item.awb,
            ndr_id=item.ndr_id,
            type=TimelineType.NDR_INGESTED,
            source=Source.INGESTION,
            details={"attempt_no": item.attempt_no, "reason_code": reason_label(item.reason_code)},
        )
        if status == "closed":  # it opened and closed while we were not looking: nobody to message
            await self._recorder.timeline(
                tx,
                tenant_ref=tenant_ref,
                awb=item.awb,
                ndr_id=item.ndr_id,
                type=TimelineType.NDR_CLOSED_IN_TMS,
                source=Source.INGESTION,
            )
            return True
        flow, draft = initial_flow(known_reason(item.reason_code), item.courier_remark, brand)
        conversation = await self._conversations.insert(
            tx,
            NewConversation(
                id=new_ulid(),
                tenant_ref=tenant_ref,
                ndr_id=item.ndr_id,
                channel=self._settings.live_channel,
                flow=flow,
                draft=Sealed(blob=self._crypto.seal(draft.model_dump_json())),
            ),
        )
        if conversation is not None:
            await self._queue.enqueue(
                tx,
                NewJob(
                    kind=JobKind.FIRST_CONTACT,
                    priority=PRIORITY_NEW if is_new else PRIORITY_BACKLOG,
                    due_at=self._clock.now(),
                    sort_at=deadline,
                    conversation_id=conversation.id,
                    dedupe_key=f"first_contact:{conversation.id}",
                    max_attempts=FIRST_CONTACT_ATTEMPTS,
                ),
            )
        return True
