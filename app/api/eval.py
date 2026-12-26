"""The graders' hooks (LLD 10 §3.9, requirements §10.2). Registered only while EVAL_HOOKS_ENABLED.

Both calls return after the agent has finished acting, including the TMS writes. The grader's key is
held in memory and stored encrypted, so a restart does not end the conversation.
"""

import json
import re
from datetime import timedelta

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.api.errors import BadRequest
from app.channels.eval import EVAL
from app.channels.inbound import InboundRouter
from app.channels.port import InboundMessage
from app.config import Settings
from app.conversation.flows import initial_flow
from app.conversation.lease import ConversationBusy, ConversationNotFound
from app.conversation.turn_service import TurnService
from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Outcome, Priority, Source, State, TimelineType
from app.core.errors import AppError
from app.core.ids import new_ulid, tenant_ref_for
from app.core.records import MessageRow, NewConversation, NewNdr, Sealed
from app.db.errors import NotFound
from app.db.pool import Database
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.eval_keys import EvalKeyRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.domain.brands import BrandService
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory
from app.tms.errors import EvalSessionExpired, TmsAuthError, TmsError
from app.tms.eval_keys import EvalKeyStore
from app.tms.models import NdrItem
from app.understanding.rules import Rules

NEW_WITHIN = timedelta(minutes=30)  # eval has no baseline sweep
FIRST_CONTACT_WITHIN = timedelta(minutes=30)
LEASE_MARGIN_S = 10.0
KEY_IDLE = timedelta(days=7)  # a stored key lasts this long after the last eval call


class TmsKeyRejected(AppError):
    code = "TMS_KEY_REJECTED"
    http_status = 401


class TmsFailed(AppError):
    code = "TMS_UNAVAILABLE"
    http_status = 502


class NdrNotFound(AppError):
    code = "NDR_NOT_FOUND"
    http_status = 404


class NdrClosed(AppError):
    code = "NDR_CLOSED"
    http_status = 409


class _Body(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class EvalStartRequest(_Body):
    awb: str = Field(min_length=1, max_length=40)
    tms_api_key: SecretStr = Field(min_length=1, max_length=200)


class EvalMessageRequest(_Body):
    text: str = Field(max_length=2000)


class EvalText(BaseModel):
    text: str


class EvalStartResponse(BaseModel):
    conversation_id: str
    messages: list[EvalText]


class EvalMessageResponse(BaseModel):
    messages: list[EvalText]


class EvalService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        clock: Clock,
        crypto: Crypto,
        recorder: Recorder,
        eval_keys: EvalKeyStore,
        tms: TmsClientFactory,
        brands: BrandService,
        turns: TurnService,
        inbound: InboundRouter,
        rules: Rules,
    ) -> None:
        self._db = db
        self._settings = settings
        self._clock = clock
        self._crypto = crypto
        self._recorder = recorder
        self._keys = eval_keys
        self._tms = tms
        self._brands = brands
        self._turns = turns
        self._inbound = inbound
        self._rules = rules
        self._conversations = ConversationRepo()
        self._messages = MessageRepo()
        self._stored_keys = EvalKeyRepo()
        self._contacts = ContactRepo(crypto)
        self._shipments = ShipmentRepo()
        self._ndrs = NdrRepo()

    def _deadline(self, seconds: float | None = None) -> Deadline:
        limit = self._settings.eval_turn_time_limit.total_seconds()
        return Deadline.after(self._clock, limit if seconds is None else seconds)

    async def start(self, request: EvalStartRequest) -> EvalStartResponse:
        deadline = self._deadline()
        item = await self._find(request, deadline)
        tenant = tenant_ref_for(request.tms_api_key)
        conversation_id, existed = await self._store(tenant, item)
        self._keys.register(conversation_id, request.tms_api_key)
        await self._save_key(conversation_id, request.tms_api_key)
        if existed:
            async with self._db.tx() as tx:
                conv = await self._conversations.get(tx, conversation_id)
        if not existed or conv.state is State.NEW:
            await self._turns.start(conversation_id, deadline=deadline)
            messages = await self._inbound.take_pickup(conversation_id)
        else:  # a repeat gets the same opener again
            async with self._db.tx() as tx:
                rows = await self._messages.list_for_conversation(tx, conversation_id)
            messages = [m for m in rows if m.kind == "opener"]
        return EvalStartResponse(conversation_id=conversation_id, messages=_texts(messages))

    async def message(self, conversation_id: str, request: EvalMessageRequest) -> EvalMessageResponse:
        async with self._db.tx() as tx:
            try:
                conv = await self._conversations.get(tx, conversation_id)
            except NotFound:
                conv = None
        if conv is None or conv.channel != EVAL:
            raise ConversationNotFound("conversation not found")
        if not request.text.strip():
            raise BadRequest("text is empty")
        # A turn on a closed conversation needs no key. After an off-topic close it can open again (SD-63).
        closed = conv.state is State.CLOSED and conv.outcome is not Outcome.OFF_TOPIC_CLOSED
        needs_key = not closed or self._rules.is_exact_stop(request.text)
        if not await self._load_key(conversation_id) and needs_key:
            raise EvalSessionExpired("the eval session has expired, start the conversation again")
        deadline = self._deadline()
        message_id = await self._inbound.accept(
            InboundMessage(EVAL, conversation_id, new_ulid(), request.text, self._clock.now())
        )
        wait = self._deadline(max(0.0, deadline.remaining() - LEASE_MARGIN_S))
        await self._turns.handle_inbound(conversation_id, message_id, deadline=deadline, wait=wait)
        return EvalMessageResponse(messages=_texts(await self._inbound.take_pickup(conversation_id)))

    async def _save_key(self, conversation_id: str, secret: SecretStr) -> None:
        sealed = self._crypto.seal(secret.get_secret_value())
        async with self._db.tx() as tx:
            await self._stored_keys.save(tx, conversation_id, sealed, self._clock.now() + KEY_IDLE)

    async def _load_key(self, conversation_id: str) -> bool:
        """Puts the stored key back in memory after a restart. False when there is no key."""
        now = self._clock.now()
        async with self._db.tx() as tx:
            sealed = await self._stored_keys.use(tx, conversation_id, now, now + KEY_IDLE)
        if self._keys.get(conversation_id) is not None:
            return True
        if sealed is None:
            return False
        self._keys.register(conversation_id, SecretStr(self._crypto.open(sealed)))
        return True

    async def _find(self, request: EvalStartRequest, deadline: Deadline) -> NdrItem:
        """Reads the NDR with the grader's key, on the rate bucket shared by that key."""
        probe = f"start:{new_ulid()}"
        try:
            self._keys.register(probe, request.tms_api_key)
            item = await self._tms.for_eval(probe).find_ndr(
                request.awb, priority=Priority.P1, deadline=deadline
            )
        except TmsAuthError:
            raise TmsKeyRejected("the TMS refused the key") from None
        except TmsError:
            raise TmsFailed("the TMS did not answer, try again") from None
        finally:
            self._keys.release(probe)
        if item is None:
            raise NdrNotFound("no NDR for that AWB")
        if item.status == "closed":
            raise NdrClosed("the NDR is closed")
        return item

    async def _store(self, tenant: str, item: NdrItem) -> tuple[str, bool]:
        """The NDR and its conversation. ``(conversation_id, it existed already)``."""
        brand = await self._brands.get(item.brand)
        flow, draft = initial_flow(item.reason_code, item.courier_remark, brand)
        now = self._clock.now()
        address = {
            "line1": item.address.line1,
            "city": item.address.city,
            "pincode": item.address.pincode,
        }
        sequence = re.search(r"\d{1,18}$", item.ndr_id)
        async with self._db.tx() as tx:
            try:
                contact = await self._contacts.upsert(
                    tx,
                    tenant,
                    item.customer.phone,
                    item.customer.name,
                    item.customer.preferred_language,
                )
            except ValueError:
                raise NdrNotFound("the NDR has no usable phone number") from None
            await self._shipments.ensure(tx, tenant, item.awb)
            first_seen = await self._ndrs.upsert(
                tx,
                NewNdr(
                    tenant_ref=tenant,
                    ndr_id=item.ndr_id,
                    ndr_seq=int(sequence[0]) if sequence else 0,
                    awb=item.awb,
                    brand=item.brand,
                    reason_code=item.reason_code.value,
                    courier_remark=item.courier_remark,
                    attempt_no=item.attempt_no,
                    attempted_at=item.attempted_at,
                    payment_mode=item.payment_mode,
                    cod_amount=item.cod_amount,
                    contact_id=contact.id,
                    address=Sealed(blob=self._crypto.seal(json.dumps(address, ensure_ascii=False))),
                    items=[line.model_dump() for line in item.items],
                    first_contact_deadline=item.attempted_at + FIRST_CONTACT_WITHIN,
                    is_new=now - item.attempted_at <= NEW_WITHIN,
                ),
            )
            if first_seen:
                await self._recorder.timeline(
                    tx,
                    tenant_ref=tenant,
                    awb=item.awb,
                    ndr_id=item.ndr_id,
                    type=TimelineType.NDR_INGESTED,
                    source=Source.INGESTION,
                    details={"attempt_no": item.attempt_no, "reason_code": item.reason_code.value},
                )
            existing = await self._conversations.get_active_for_ndr(tx, tenant, item.ndr_id)
            if existing is None:
                created = await self._conversations.insert(
                    tx,
                    NewConversation(
                        id=new_ulid(),
                        tenant_ref=tenant,
                        ndr_id=item.ndr_id,
                        channel=EVAL,
                        flow=flow,
                        draft=Sealed(blob=self._crypto.seal(draft.model_dump_json())),
                    ),
                )
                if created is not None:
                    return created.id, False
                existing = await self._conversations.get_active_for_ndr(tx, tenant, item.ndr_id)
        if existing is None or existing.channel != EVAL:  # our own chat holds this NDR
            raise ConversationBusy("another conversation is active for this shipment")
        return existing.id, True


def _texts(messages: list[MessageRow]) -> list[EvalText]:
    return [EvalText(text=m.text or "") for m in messages]


def eval_router(service: EvalService) -> APIRouter:
    router = APIRouter(prefix="/api/eval", tags=["Eval"])

    @router.post("/conversations", status_code=201)
    async def start(request: EvalStartRequest) -> EvalStartResponse:
        return await service.start(request)

    @router.post("/conversations/{conversation_id}/messages")
    async def message(conversation_id: str, request: EvalMessageRequest) -> EvalMessageResponse:
        return await service.message(conversation_id, request)

    return router
