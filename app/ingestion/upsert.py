"""Stores one feed page in the caller's transaction (LLD 03 §3.6, §3.8).

A new NDR gets its shipment, contact, event, conversation and first_contact job together. A record
that cannot be used is parked, and never affects the others on its page.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta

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
from app.tms.models import BadItem, FeedPage, NdrItem

log = logging.getLogger(__name__)

FIRST_CONTACT_WITHIN = timedelta(minutes=30)
PRIORITY_NEW = Priority.P2
PRIORITY_BACKLOG = 4  # below every live job (LLD 04 §1.1)
FIRST_CONTACT_ATTEMPTS = 6
NDR_CLOSED_PRIORITY = 3


@dataclass
class UpsertResult:
    inserted: list[str] = field(default_factory=list)  # ndr ids first seen in this call
    parked: int = 0  # records that could not be used
    unparked: int = 0  # stored now, after they had been parked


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

    async def brands_for(self, page: FeedPage) -> dict[str, BrandConfig]:
        """Read before the page transaction: the brand service opens its own."""
        names = {item.brand for item in page.items if isinstance(item, NdrItem)}
        return {name: await self._brands.get(name) for name in names}

    async def upsert_page(
        self,
        tx: Tx,
        tenant_ref: str,
        page: FeedPage,
        baseline_done: bool,
        brands: Mapping[str, BrandConfig],
    ) -> UpsertResult:
        result = UpsertResult()
        ids = [item.ndr_id for item in page.items if item.ndr_id is not None]
        known = await self._ndrs.existing_ids(tx, tenant_ref, ids)
        await self._ndrs.touch_open(tx, tenant_ref, sorted(known))
        for item in page.items:
            if item.ndr_id in known:
                continue
            if isinstance(item, BadItem):
                await self._park(tx, tenant_ref, item, item.field, result)
                continue
            reason = "customer.phone"
            try:
                normalise_phone(item.customer.phone)
                reason = "store_failed"
                async with tx.savepoint():
                    inserted = await self._insert(tx, tenant_ref, item, brands[item.brand], baseline_done)
            except (ValueError, OverflowError, *ROW_REFUSED):  # the values, not the database, are at fault
                await self._park(tx, tenant_ref, item, reason, result)
                continue
            known.add(item.ndr_id)
            if inserted:
                result.inserted.append(item.ndr_id)
        result.unparked = await self._parked.remove(tx, tenant_ref, sorted(known))
        return result

    async def _park(
        self, tx: Tx, tenant_ref: str, item: BadItem | NdrItem, reason: str, result: UpsertResult
    ) -> None:
        payload = item.raw if isinstance(item, BadItem) else item.model_dump(mode="json")
        result.parked += 1
        if await self._parked.park(
            tx, tenant_ref, item.ndr_id, reason=reason, payload=payload, at=self._clock.now()
        ):
            log.warning("ingestion.item_parked", extra={"ndr_id": item.ndr_id, "code": reason})

    async def mark_closed(self, tx: Tx, tenant_ref: str, ndr_id: str) -> bool:
        """Closes the NDR and queues ndr_closed for its conversation. True when it was open."""
        if not await self._ndrs.mark_closed(tx, tenant_ref, ndr_id):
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
        brand: BrandConfig,
        baseline_done: bool,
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
                is_new=baseline_done,
            ),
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
                    priority=PRIORITY_NEW if baseline_done else PRIORITY_BACKLOG,
                    due_at=self._clock.now(),
                    sort_at=deadline,
                    conversation_id=conversation.id,
                    dedupe_key=f"first_contact:{conversation.id}",
                    max_attempts=FIRST_CONTACT_ATTEMPTS,
                ),
            )
        return True
