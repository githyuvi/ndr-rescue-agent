"""The ops console: conversations, timeline, takeover, desk replies and actions, alerts (LLD 10 §3.4, §3.8).

No business rules here: desk writes go through TurnService and desk messages through the gate.
Customer details are returned raw to signed-in ops users only (Arch A5).
"""

import base64
import binascii
import json
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, ClassVar

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.auth import OpsAuth, OpsUser, check_origin
from app.api.errors import BadRequest
from app.conversation.turn_service import NotAssigned, TurnService
from app.conversation.types import Draft
from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Action, Mode, Outcome, ReasonReading, Source, State, TimelineType, WriteStatus
from app.core.errors import AppError
from app.core.ids import new_ulid
from app.core.records import ConversationRow, MessageRow, NdrRow, NewOutbound, StopPlan, WriteRow
from app.db.pool import Database
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationFilter, ConversationRepo
from app.db.repos.history import CostRepo, TimelineRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.ops import AlertRepo
from app.db.repos.shipments import NdrRepo
from app.db.tx import Tx
from app.llm.types import CostRange
from app.outbound.gate import Blocked, Failed, OutboundGate
from app.outbound.guardrail import Block, Guardrail
from app.recorder.events import ConversationUpdated
from app.recorder.recorder import Recorder
from app.understanding.masker import KnownPII, Masker
from app.writeback import reads

DESK_ACTION_BUDGET_S = 20.0
RESOLVE_NOTE_MAX = 500


class BadCursor(AppError):
    code: ClassVar[str] = "BAD_CURSOR"
    http_status: ClassVar[int] = 400


class IfMatchRequired(AppError):
    code: ClassVar[str] = "IF_MATCH_REQUIRED"
    http_status: ClassVar[int] = 428


class TakenByOther(AppError):
    code: ClassVar[str] = "TAKEN_BY_OTHER"
    http_status: ClassVar[int] = 409


class VersionConflict(AppError):
    code: ClassVar[str] = "VERSION_CONFLICT"
    http_status: ClassVar[int] = 409


class OptedOut(AppError):
    code: ClassVar[str] = "OPTED_OUT"
    http_status: ClassVar[int] = 409


class MessageBlocked(AppError):
    code: ClassVar[str] = "MESSAGE_BLOCKED"
    http_status: ClassVar[int] = 409


class GuardrailBlocked(AppError):
    code: ClassVar[str] = "GUARDRAIL_BLOCKED"
    http_status: ClassVar[int] = 422


# ----- response models -----


class ConversationSummary(BaseModel):
    id: str
    ndr_id: str
    awb: str
    brand: str
    reason_code: str  # as the TMS sent it: any text
    understood_reason: ReasonReading | None  # null when the code is one of ours, or not read yet (SD-58)
    channel: str
    language: str | None
    state: State
    mode: Mode
    assigned_to: int | None
    outcome: Outcome | None
    needs_ops: bool
    needs_ops_reason: str | None
    is_new: bool
    deadline_at: datetime
    first_contact_at: datetime | None
    last_message_at: datetime | None
    cost_usd: CostRange | None
    version: int
    updated_at: datetime


class CustomerView(BaseModel):
    name: str
    phone: str
    preferred_language: str | None
    opted_out: bool


class NdrView(BaseModel):
    attempt_no: int
    attempted_at: datetime
    courier_remark: str | None
    payment_mode: str
    cod_amount: Decimal | None
    address: dict[str, Any]
    items: list[dict[str, Any]]


class MessageView(BaseModel):
    id: str
    direction: str
    author: str
    text: str | None
    language: str | None
    kind: str
    delivery: str
    block_reason: str | None
    at: datetime


class WriteActionView(BaseModel):
    id: str
    action: Action
    payload: dict[str, Any]
    status: WriteStatus
    reject_code: str | None
    attempts: int
    replayed: bool
    source: str
    created_at: datetime
    settled_at: datetime | None


class ConversationDetail(ConversationSummary):
    customer: CustomerView
    ndr: NdrView
    messages: list[MessageView]
    writes: list[WriteActionView]
    pending_details: dict[str, Any]
    tries: dict[str, int]
    stop_plan: StopPlan | None


class TimelineEventView(BaseModel):
    id: int
    awb: str
    type: str
    source: str
    at: datetime
    details: dict[str, Any]


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    next_cursor: str | None


class TimelinePage(BaseModel):
    items: list[TimelineEventView]
    next_cursor: str | None


class AlertView(BaseModel):
    kind: str
    since: datetime
    detail: dict[str, Any]


class ModeView(BaseModel):
    mode: Mode
    assigned_to: int | None
    version: int


class WriteAccepted(BaseModel):
    write_id: str
    status: WriteStatus


# ----- request models -----


class _Body(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, str_strip_whitespace=True)


class DeskMessage(_Body):
    text: str = Field(min_length=1, max_length=1000)


class DeskActionRequest(_Body):
    action: str = Field(max_length=20)
    payload: dict[str, Any] = {}


class OpsResolvedRequest(_Body):
    note: str = Field(max_length=RESOLVE_NOTE_MAX)


# ----- cursors -----


def encode_cursor(updated_at: datetime, conversation_id: str) -> str:
    raw = f"{updated_at.isoformat()}|{conversation_id}".encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        at, conversation_id = raw.split("|")
        when = datetime.fromisoformat(at)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise BadCursor("the cursor is not valid") from None
    if when.tzinfo is None or not conversation_id:
        raise BadCursor("the cursor is not valid")
    return when, conversation_id


def parse_if_match(value: str | None) -> int:
    if value is None:
        raise IfMatchRequired("send the conversation version in If-Match")
    version = value.strip().removeprefix("W/").strip('"')
    if not (version.isascii() and version.isdigit() and len(version) <= 9):
        raise BadRequest("If-Match must be the conversation version")
    return int(version)


def _message(m: MessageRow) -> MessageView:
    return MessageView(
        id=m.id,
        direction=m.direction,
        author=m.author,
        text=m.text,
        language=m.language,
        kind=m.kind,
        delivery=m.delivery,
        block_reason=m.block_reason,
        at=m.created_at,
    )


class ConsoleService:
    def __init__(
        self,
        *,
        db: Database,
        clock: Clock,
        crypto: Crypto,
        recorder: Recorder,
        turns: TurnService,
        gate: OutboundGate,
        guardrail: Guardrail | None = None,
    ) -> None:
        self._db = db
        self._clock = clock
        self._crypto = crypto
        self._recorder = recorder
        self._turns = turns
        self._gate = gate
        self._guardrail = guardrail or Guardrail()
        self._masker = Masker()
        self._conversations = ConversationRepo()
        self._contacts = ContactRepo(crypto)
        self._ndrs = NdrRepo()
        self._messages = MessageRepo()
        self._costs = CostRepo()
        self._timeline = TimelineRepo()
        self._alerts = AlertRepo()

    # ----- reads -----

    async def list_conversations(
        self, where: ConversationFilter, cursor: str | None, limit: int
    ) -> ConversationPage:
        after = decode_cursor(cursor) if cursor else None
        async with self._db.tx() as tx:
            rows = await self._conversations.list_page(tx, where, after=after, limit=limit + 1)
            page = rows[:limit]
            items = await self._summaries(tx, page)
        more = len(rows) > limit
        return ConversationPage(
            items=items,
            next_cursor=encode_cursor(page[-1].updated_at, page[-1].id) if more else None,
        )

    async def detail(self, conversation_id: str) -> ConversationDetail:
        async with self._db.tx() as tx:
            conv = await self._conversations.get(tx, conversation_id)
            summary = (await self._summaries(tx, [conv]))[0]
            ndr = await self._ndrs.get(tx, conv.tenant_ref, conv.ndr_id)
            contact = await self._contacts.get(tx, ndr.contact_id)
            messages = await self._messages.list_for_conversation(tx, conversation_id)
            writes = await reads.list_writes(tx, conversation_id)
        return ConversationDetail(
            **summary.model_dump(),
            customer=CustomerView(
                name=contact.name.reveal(self._crypto),
                phone=contact.phone.reveal(self._crypto),
                preferred_language=contact.preferred_language,
                opted_out=contact.opted_out,
            ),
            ndr=NdrView(
                attempt_no=ndr.attempt_no,
                attempted_at=ndr.attempted_at,
                courier_remark=ndr.courier_remark,
                payment_mode=ndr.payment_mode,
                cod_amount=ndr.cod_amount,
                address=self._address(ndr),
                items=ndr.items,
            ),
            messages=[_message(m) for m in messages],
            writes=[self._write(w) for w in writes],
            pending_details=self._draft(conv).model_dump(mode="json"),
            tries=conv.tries,
            stop_plan=conv.stop_plan,
        )

    async def timeline(self, awb: str, cursor: str | None, limit: int) -> TimelinePage:
        if cursor and not (cursor.isascii() and cursor.isdigit() and len(cursor) <= 18):
            raise BadCursor("the cursor is not valid")
        async with self._db.tx() as tx:
            if not await self._timeline.knows_awb(tx, awb):
                raise _ShipmentNotFound("shipment not found")
            rows = await self._timeline.list_for_awb(
                tx, None, awb, after_id=int(cursor or 0), limit=limit + 1
            )
        page = rows[:limit]
        return TimelinePage(
            items=[
                TimelineEventView(
                    id=r.id, awb=r.awb, type=r.type, source=r.source, at=r.at, details=r.details
                )
                for r in page
            ],
            next_cursor=str(page[-1].id) if len(rows) > limit else None,
        )

    async def alerts(self) -> list[AlertView]:
        async with self._db.tx() as tx:
            return [AlertView.model_validate(a) for a in await self._alerts.list_active(tx)]

    # ----- takeover and handback -----

    async def takeover(self, conversation_id: str, user: OpsUser, version: int) -> ModeView:
        """No lease is needed: the gate blocks agent messages from this commit on (I3)."""
        async with self._db.tx() as tx:
            new_version = await self._conversations.set_mode(
                tx,
                conversation_id,
                expected_version=version,
                mode=Mode.HUMAN,
                assigned_to=user.id,
                allow_from_user=user.id,
            )
            conv = await self._conversations.get(tx, conversation_id)
            if new_version is None:
                if conv.mode is Mode.HUMAN and conv.assigned_to != user.id:
                    raise TakenByOther("another user has taken over this conversation")
                raise VersionConflict("the conversation has changed, reload it", version=conv.version)
            await self._mode_changed(tx, conv, TimelineType.TAKEOVER, user)
        return ModeView(mode=Mode.HUMAN, assigned_to=user.id, version=new_version)

    async def handback(self, conversation_id: str, user: OpsUser) -> ModeView:
        lead = user.role == "ops_lead"
        async with self._db.tx() as tx:
            conv = await self._conversations.get(tx, conversation_id)
            if not lead and not (conv.mode is Mode.HUMAN and conv.assigned_to == user.id):
                raise NotAssigned("this conversation is not yours")
            if conv.mode is Mode.AGENT:
                return ModeView(mode=Mode.AGENT, assigned_to=None, version=conv.version)
            version = await self._conversations.set_mode(
                tx,
                conversation_id,
                expected_version=None,
                mode=Mode.AGENT,
                assigned_to=None,
                allow_from_user=None if lead else user.id,
            )
            if version is None:  # someone else took it in between
                raise NotAssigned("this conversation is not yours")
            conv = await self._conversations.get(tx, conversation_id)
            await self._mode_changed(tx, conv, TimelineType.HANDBACK, user)
        return ModeView(mode=Mode.AGENT, assigned_to=None, version=version)

    # ----- desk message, desk action, ops resolved -----

    async def send_message(self, conversation_id: str, user: OpsUser, text: str) -> MessageView:
        async with self._db.tx() as tx:
            conv = await self._conversations.get(tx, conversation_id)
        if conv.mode is not Mode.HUMAN or conv.assigned_to != user.id:
            raise NotAssigned("take over the conversation first")
        check = self._guardrail.check(text, conv.language, reviewed_template=False)  # SD-24
        if isinstance(check, Block):
            raise GuardrailBlocked("the message is not allowed", term=check.term or check.reason)
        async with self._db.tx() as tx:
            message = await self._messages.insert_outbound(
                tx,
                NewOutbound(
                    id=new_ulid(),
                    conversation_id=conversation_id,
                    channel=conv.channel,
                    author="human",
                    author_user_id=user.id,
                    kind="human",
                    text=text,
                    language=conv.language,
                ),
            )
            await self._conversations.record_message_at(tx, conversation_id)
        result = await self._gate.send(message.id)
        if isinstance(result, Blocked):
            if result.reason == "opted_out":
                raise OptedOut("the customer has opted out")
            raise MessageBlocked("the message could not be sent", reason=result.reason)
        if isinstance(result, Failed):
            raise MessageBlocked("the message could not be sent", reason=result.error)
        async with self._db.tx() as tx:
            return _message(await self._messages.get(tx, message.id))

    async def action(
        self, conversation_id: str, user: OpsUser, request: DeskActionRequest
    ) -> WriteAccepted:
        async with self._db.tx() as tx:
            await self._conversations.get(tx, conversation_id)  # 404 before the lease
        view = await self._turns.desk_action(
            conversation_id,
            user,
            request.action,
            request.payload,
            deadline=Deadline.after(self._clock, DESK_ACTION_BUDGET_S),
        )
        return WriteAccepted(write_id=view.write_id, status=view.status)

    async def ops_resolved(self, conversation_id: str, user: OpsUser, note: str) -> None:
        async with self._db.tx() as tx:
            conv = await self._conversations.get(tx, conversation_id)
            ndr = await self._ndrs.get(tx, conv.tenant_ref, conv.ndr_id)
            contact = await self._contacts.get(tx, ndr.contact_id)
        address, draft = self._address(ndr), self._draft(conv)
        known = KnownPII(
            name_tokens=tuple(contact.name.reveal(self._crypto).split()),
            phone=contact.phone.reveal(self._crypto),
            line1=address.get("line1") or "",
            city=address.get("city") or "",
            pincode=address.get("pincode") or "",
            draft_landmark=draft.address.landmark,
            draft_line1=draft.address.line1,
        )
        masked, _ = self._masker.mask(note, known)
        await self._turns.ops_resolved(conversation_id, user, masked)

    # ----- details -----

    async def _summaries(self, tx: Tx, rows: list[ConversationRow]) -> list[ConversationSummary]:
        ndrs = await self._ndrs.get_many(tx, [(c.tenant_ref, c.ndr_id) for c in rows])
        costs = await self._costs.totals(tx, [c.id for c in rows])
        summaries = []
        for conv in rows:
            ndr = ndrs[conv.tenant_ref, conv.ndr_id]
            summaries.append(
                ConversationSummary(
                    id=conv.id,
                    ndr_id=conv.ndr_id,
                    awb=ndr.awb,
                    brand=ndr.brand,
                    reason_code=ndr.reason_code,
                    understood_reason=conv.understood_reason,
                    channel=conv.channel,
                    language=conv.language,
                    state=conv.state,
                    mode=conv.mode,
                    assigned_to=conv.assigned_to,
                    outcome=conv.outcome,
                    needs_ops=conv.needs_ops,
                    needs_ops_reason=conv.needs_ops_reason,
                    is_new=ndr.is_new,
                    deadline_at=ndr.first_contact_deadline,
                    first_contact_at=conv.first_contact_at,
                    last_message_at=conv.last_message_at,
                    cost_usd=costs.get(conv.id),
                    version=conv.version,
                    updated_at=conv.updated_at,
                )
            )
        return summaries

    async def _mode_changed(
        self, tx: Tx, conv: ConversationRow, type_: TimelineType, user: OpsUser
    ) -> None:
        ndr = await self._ndrs.get(tx, conv.tenant_ref, conv.ndr_id)
        await self._recorder.timeline(
            tx,
            tenant_ref=conv.tenant_ref,
            awb=ndr.awb,
            ndr_id=conv.ndr_id,
            conversation_id=conv.id,
            type=type_,
            source=Source.HUMAN,
            details={"user_id": user.id},
        )
        await self._recorder.notify(
            tx, ConversationUpdated(conversation_id=conv.id, state=conv.state, mode=conv.mode)
        )

    def _address(self, ndr: NdrRow) -> dict[str, Any]:
        return json.loads(ndr.address.reveal(self._crypto))

    def _draft(self, conv: ConversationRow) -> Draft:
        if conv.draft is None:
            return Draft()
        try:
            return Draft.model_validate_json(conv.draft.reveal(self._crypto))
        except (ValidationError, AppError):
            return Draft()

    def _write(self, w: WriteRow) -> WriteActionView:
        return WriteActionView(
            id=w.id,
            action=w.action,
            payload=reads.write_body(w, self._crypto).model_dump(mode="json"),
            status=w.status,
            reject_code=w.reject_code,
            attempts=w.attempts,
            replayed=w.replayed,
            source=w.source,
            created_at=w.created_at,
            settled_at=w.settled_at,
        )


class _ShipmentNotFound(AppError):
    code: ClassVar[str] = "NOT_FOUND"
    http_status: ClassVar[int] = 404


def console_router(
    *,
    db: Database,
    clock: Clock,
    crypto: Crypto,
    recorder: Recorder,
    turns: TurnService,
    gate: OutboundGate,
    auth: OpsAuth,
) -> APIRouter:
    service = ConsoleService(
        db=db, clock=clock, crypto=crypto, recorder=recorder, turns=turns, gate=gate
    )
    router = APIRouter(prefix="/api", dependencies=[Depends(check_origin), Depends(auth.require_ops)])
    signed_in = Annotated[OpsUser, Depends(auth.require_ops)]

    @router.get("/conversations", tags=["Conversations"])
    async def conversations(
        state: State | None = None,
        outcome: Outcome | None = None,
        reason_code: str | None = None,
        brand: str | None = None,
        language: str | None = None,
        mode: Mode | None = None,
        needs_ops: bool | None = None,
        is_new: bool | None = None,
        assigned_to: int | None = None,
        channel: str | None = None,
        q: Annotated[str | None, Query(max_length=64)] = None,
        cursor: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
    ) -> ConversationPage:
        where = ConversationFilter(
            state=state,
            outcome=outcome,
            reason_code=reason_code,
            brand=brand,
            language=language,
            mode=mode,
            needs_ops=needs_ops,
            is_new=is_new,
            assigned_to=assigned_to,
            channel=channel,
            q=q or None,
        )
        return await service.list_conversations(where, cursor, limit)

    @router.get("/conversations/{conversation_id}", tags=["Conversations"])
    async def conversation(conversation_id: str) -> ConversationDetail:
        return await service.detail(conversation_id)

    @router.get("/shipments/{awb}/timeline", tags=["Shipments"])
    async def timeline(
        awb: str,
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
    ) -> TimelinePage:
        return await service.timeline(awb, cursor, limit)

    @router.get("/alerts", tags=["Alerts"])
    async def alerts() -> list[AlertView]:
        return await service.alerts()

    @router.post("/conversations/{conversation_id}/takeover", tags=["Conversations"])
    async def takeover(
        conversation_id: str,
        user: signed_in,
        if_match: Annotated[str | None, Header()] = None,
    ) -> ModeView:
        return await service.takeover(conversation_id, user, parse_if_match(if_match))

    @router.post("/conversations/{conversation_id}/handback", tags=["Conversations"])
    async def handback(conversation_id: str, user: signed_in) -> ModeView:
        return await service.handback(conversation_id, user)

    @router.post("/conversations/{conversation_id}/messages", tags=["Conversations"], status_code=201)
    async def message(conversation_id: str, body: DeskMessage, user: signed_in) -> MessageView:
        return await service.send_message(conversation_id, user, body.text)

    @router.post("/conversations/{conversation_id}/actions", tags=["Conversations"], status_code=202)
    async def action(
        conversation_id: str, body: DeskActionRequest, user: signed_in
    ) -> WriteAccepted:
        return await service.action(conversation_id, user, body)

    @router.post("/conversations/{conversation_id}/ops-resolved", tags=["Conversations"])
    async def ops_resolved(
        conversation_id: str, body: OpsResolvedRequest, user: signed_in
    ) -> Response:
        await service.ops_resolved(conversation_id, user, body.note)
        return Response(status_code=200)

    return router
