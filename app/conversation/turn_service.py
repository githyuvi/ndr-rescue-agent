"""The only code that changes a conversation (I4, LLD 05 §3): it takes the lease, loads, observes,
asks ``decide``, commits, sends, runs the writes and applies their results.

Lock order in every transaction: shipment (write-back), then conversation, then contact.
"""

import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any, ClassVar, Literal, Protocol

from app.config import Settings
from app.conversation.decide import (
    MIN_CONFIDENCE,
    REOPENABLE,
    can_reopen,
    classify,
    decide,
    decide_after_write,
    decide_refused,
    left_with_ops,
    no_reply_decision,
    not_fixable_decision,
    reminder_decision,
    stop_decision,
)
from app.conversation.flows import FIRST_QUESTION, RESCUED, initial_flow, opener_key, opener_language
from app.conversation.lease import ConversationNotFound, LeaseManager
from app.conversation.types import (
    ContactFacts,
    Decision,
    Draft,
    NdrFacts,
    Observation,
    Question,
    SettledWrite,
    Stop,
    TurnContext,
    TurnResult,
    WritesSummary,
    WriteStatusView,
)
from app.core.clock import Clock
from app.core.crypto import Crypto, CryptoError
from app.core.deadline import Deadline
from app.core.enums import (
    Action,
    AlertKind,
    Flow,
    JobKind,
    Language,
    Mode,
    Outcome,
    Priority,
    ReasonCode,
    ReasonReading,
    Slot,
    Source,
    State,
    TimelineType,
    WriteStatus,
)
from app.core.errors import AppError
from app.core.ids import new_ulid
from app.core.records import (
    ConversationChanges,
    ConversationRef,
    ConversationRow,
    LeaseGrant,
    MessageRow,
    NdrRow,
    NewJob,
    Sealed,
    StopPlan,
    TimelineSpec,
    WriteRow,
)
from app.core.replies import ReplySpec, TemplateRef
from app.core.writes import (
    Confirmed,
    Failed,
    Pending,
    Reconciled,
    Refused,
    Rejected,
    WriteHandle,
    WriteResult,
)
from app.db.errors import NotFound
from app.db.pool import Database
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.ops import PincodeCacheRepo
from app.db.repos.shipments import NdrRepo
from app.db.tx import Tx
from app.domain.address import address_hint, parse_address
from app.domain.brands import BrandService
from app.domain.dates import RTO_REASON, validate_concrete
from app.domain.dates import Rejected as DateRejected
from app.domain.pincode import Serviceable, check_pincode, pincode_format
from app.domain.reasons import known_reason
from app.domain.remark import parcel_is_gone
from app.jobs.queue import JobQueue
from app.outbound.composer import ComposeContext, ReplyComposer, record_guardrail_trip
from app.outbound.gate import OutboundGate
from app.recorder.events import ConversationUpdated
from app.recorder.recorder import Recorder
from app.tms.client import TmsClientFactory
from app.understanding import rules as rule_types
from app.understanding.gateway import LlmGateway
from app.understanding.masker import KnownPII, MaskedText, Masker
from app.understanding.rules import Rules, derive_language
from app.understanding.schema import GatewayError, Intent, ReasonInput, Understanding, UnderstandInput
from app.understanding.script import Script, detect_script
from app.writeback import reads
from app.writeback.executor import WriteBack

log = logging.getLogger(__name__)

TimerKind = Literal["reminder", "handover"]
DeskAction = Literal["reattempt", "address", "prepaid", "rto", "opt_out"]

LLM_BUDGET_S = 12.0
# The TMS can ask for up to 33 s after a 429. Both allow one such wait; the turn's own deadline caps them.
PINCODE_BUDGET_S = 35.0
WRITE_BUDGET_S = 35.0

_EXPECTING: dict[Question, tuple[str, ...]] = {
    Question.DAY: ("day", "slot"),
    Question.SLOT: ("slot",),
    Question.ACCEPTANCE: ("acceptance",),
    Question.REASON: ("reason",),
    Question.OPTIONS: ("reason",),
    Question.CONFIRM: ("yes_no",),
    Question.ORDER: ("yes_no",),
    Question.WHAT_WRONG: ("reason",),
    Question.WHOSE: ("whose_order",),
}
_LLM_FLOW = {Flow.RESCHEDULE: "reschedule", Flow.PREPAID: "prepaid", Flow.REFUSAL: "refusal",
             Flow.CANCEL: "cancel"}  # fmt: skip
_LLM_STATE = (State.OPENED, State.REMINDED, State.COLLECTING, State.CONFIRMING, State.CLOSED)
_REOPENED = (State.COLLECTING, State.CONFIRMING, State.HANDED_OVER)
_ASKING = (State.COLLECTING, State.CONFIRMING)  # a question of ours is open


class NotAssigned(AppError):
    code: ClassVar[str] = "NOT_ASSIGNED"
    http_status: ClassVar[int] = 403


class InvalidAction(AppError):
    code: ClassVar[str] = "VALIDATION_FAILED"
    http_status: ClassVar[int] = 422


class WriteNotAllowed(AppError):
    code: ClassVar[str] = "LEDGER_REFUSED"  # LLD 10 §2
    http_status: ClassVar[int] = 409


class DeskUser(Protocol):
    id: int
    role: str  # 'desk' or 'ops_lead'


@dataclass
class _Sent:
    """What one call has posted and written so far."""

    message_ids: list[str] = field(default_factory=list)
    writes: dict[str, WriteStatusView] = field(default_factory=dict)


class TurnService:
    def __init__(
        self,
        *,
        db: Database,
        settings: Settings,
        clock: Clock,
        crypto: Crypto,
        recorder: Recorder,
        queue: JobQueue,
        gate: OutboundGate,
        writeback: WriteBack,
        brands: BrandService,
        tms: TmsClientFactory,
        gateway: LlmGateway,
        rules: Rules,
        composer: ReplyComposer | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._clock = clock
        self._crypto = crypto
        self._recorder = recorder
        self._queue = queue
        self._gate = gate
        self._writeback = writeback
        self._brands = brands
        self._tms = tms
        self._gateway = gateway
        self._rules = rules
        self._composer = composer or ReplyComposer()
        self._masker = Masker()
        self.leases = LeaseManager(db, recorder, clock)
        self._conversations = ConversationRepo()
        self._messages = MessageRepo()
        self._contacts = ContactRepo(crypto)
        self._ndrs = NdrRepo()
        self._pincodes = PincodeCacheRepo()

    # ----------------------------------------------------------------------------------- entry points

    async def start(self, conversation_id: str, *, deadline: Deadline) -> TurnResult:
        """First contact: sends the opener, or leaves a reason that the customer cannot fix to ops.
        Does nothing unless the conversation is NEW."""
        done = _Sent()
        async with self.leases.hold(conversation_id) as lease:
            ctx = await self._load(conversation_id)
            reading = None
            if self._may_open(ctx) and ctx.ndr.reason_code is None:
                reading = await self._read_reason(ctx, deadline)
                # That took seconds: a STOP on another shipment or a takeover may have come in.
                ctx = await self._load(conversation_id)
                ctx = replace(ctx, ndr=replace(ctx.ndr, reason_code=reading.reason))
            conv = ctx.conv
            if conv.state is not State.NEW or conv.mode is not Mode.AGENT:
                return await self._result(conversation_id, done)
            if ctx.contact.opted_out:  # an earlier STOP on this contact: no message, no TMS write
                closed = Decision(
                    changes=ConversationChanges(
                        state=State.CLOSED,
                        outcome=Outcome.OPTED_OUT,
                        outcome_reason="suppressed_contact",
                        resolved_at=ctx.now,
                    ),
                    timeline=(TimelineSpec(TimelineType.CONVERSATION_CLOSED, {"outcome": "opted_out"}),),
                )
                await self._apply(lease, ctx, closed, done=done)
            elif self._may_open(ctx):
                await self._open(lease, ctx, reading, done)
            return await self._result(conversation_id, done)

    async def handle_inbound(
        self, conversation_id: str, message_id: str, *, deadline: Deadline, wait: Deadline | None = None
    ) -> TurnResult:
        """One customer turn. ``wait``: how long to wait for the lease; None raises at once."""
        done = _Sent()
        async with self.leases.hold(conversation_id, wait=wait) as lease:
            ctx = await self._load(conversation_id)
            async with self._db.tx() as tx:
                message = await self._messages.get(tx, message_id)
            if message.conversation_id != conversation_id or message.processed_at is not None:
                return await self._result(conversation_id, done)
            await self._turn(lease, ctx, message, deadline, done)
            return await self._result(conversation_id, done)

    async def on_timer(self, conversation_id: str, kind: TimerKind, after: str | None = None) -> TurnResult:
        """The reminder and the handover, with the guards of LLD 04 §3.3.

        ``after``: the customer message that the unanswered question replied to (SD-78), or None for a
        customer who has never written (SD-12)."""
        done = _Sent()
        async with self.leases.hold(conversation_id) as lease:
            ctx = await self._load(conversation_id)
            conv = ctx.conv
            silent = conv.last_inbound_at is None and conv.mode is Mode.AGENT
            if after is not None:
                await self._on_silence(lease, ctx, kind, after, done)
            elif kind == "reminder":
                if (
                    silent
                    and conv.state is State.OPENED
                    and conv.reminder_sent_at is None
                    and not ctx.contact.opted_out
                    and await self._opener_sent(conversation_id)
                ):
                    reminder = Decision(
                        changes=ConversationChanges(state=State.REMINDED, reminder_sent_at=ctx.now),
                        replies=(ReplySpec((TemplateRef("reminder"),), "reminder"),),
                        jobs=(self._timer_job(conv, JobKind.HANDOVER, ctx),),
                    )
                    await self._apply(lease, ctx, reminder, done=done)
            elif silent and conv.state is State.REMINDED:
                await self._apply(lease, ctx, no_reply_decision(), done=done)
            return await self._result(conversation_id, done)

    async def _on_silence(
        self, lease: LeaseGrant, ctx: TurnContext, kind: TimerKind, after: str, done: _Sent
    ) -> None:
        """SD-78: the customer replied and then left a question unanswered. One reminder, then ops."""
        conv = ctx.conv
        if conv.mode is not Mode.AGENT or conv.state not in _ASKING or ctx.contact.opted_out:
            return
        async with self._db.tx() as tx:
            latest = await self._last_inbound(tx, conv.id)
        if latest != after:  # they have written since
            return
        if kind == "handover":
            if conv.reminder_sent_at is not None:
                await self._apply(lease, ctx, no_reply_decision(), done=done)
            return
        if conv.reminder_sent_at is None:
            reminder = reminder_decision(ctx)
            jobs = (self._timer_job(conv, JobKind.HANDOVER, ctx, after=after),)
            await self._apply(lease, ctx, replace(reminder, jobs=jobs), done=done)

    async def _last_inbound(self, tx: Tx, conversation_id: str) -> str | None:
        rows = await self._messages.list_for_conversation(tx, conversation_id)
        return next((m.id for m in reversed(rows) if m.direction == "in"), None)

    async def on_write_settled(self, conversation_id: str, write_id: str) -> TurnResult:
        """Applies a background result. Safe to call twice and for a result already applied."""
        done = _Sent()
        async with self.leases.hold(conversation_id) as lease:
            ctx = await self._load(conversation_id)
            if ctx.conv.state is State.STOPPING:
                await self._advance_stop(lease, self._deadline(WRITE_BUDGET_S), done)
            elif ctx.conv.state is State.WRITING:
                async with self._db.tx() as tx:
                    write = await reads.get_write(tx, write_id)
                result = _stored(write)
                if result is not None and write.action is not Action.OPT_OUT:
                    await self._apply_results(lease, [self._settled(write, result)], done)
            return await self._result(conversation_id, done)

    async def on_ndr_closed(self, conversation_id: str) -> TurnResult:
        done = _Sent()
        async with self.leases.hold(conversation_id) as lease:
            ctx = await self._load(conversation_id)
            if ctx.conv.state not in (State.CLOSED, State.STOPPING):
                active = [w for a, w in ctx.writes.by_action.items() if ctx.writes.active(a)]
                if active:  # our write probably closed the NDR: settle it now
                    for write in active:
                        await self._writeback.execute(
                            write.id, deadline=self._deadline(WRITE_BUDGET_S), background=True
                        )
                else:
                    if results := self._unapplied(ctx):  # our write closed it, and nobody said so yet
                        await self._apply_results(lease, results, done)
                        ctx = await self._load(conversation_id)
                    if ctx.conv.state not in (State.CLOSED, State.STOPPING):
                        closed = Decision(
                            changes=ConversationChanges(
                                state=State.CLOSED, outcome=Outcome.CLOSED_IN_TMS, resolved_at=ctx.now
                            ),
                            timeline=(TimelineSpec(TimelineType.NDR_CLOSED_IN_TMS),),
                        )
                        await self._apply(lease, ctx, closed, done=done)
            return await self._result(conversation_id, done)

    async def advance_stop_plan(self, conversation_id: str, *, deadline: Deadline) -> TurnResult:
        done = _Sent()
        async with self.leases.hold(conversation_id) as lease:
            await self._advance_stop(lease, deadline, done)
            return await self._result(conversation_id, done)

    async def desk_action(
        self,
        conversation_id: str,
        user: DeskUser,
        action: DeskAction,
        payload: Mapping[str, Any],
        *,
        deadline: Deadline,
    ) -> WriteStatusView:
        """A write by the desk (LLD 05 §3.10). No agent message is sent for it."""
        done = _Sent()
        wait = self._deadline(5.0)
        async with self.leases.hold(conversation_id, wait=wait) as lease:
            ctx = await self._load(conversation_id)
            if user.role != "ops_lead" and ctx.conv.assigned_to != user.id:
                raise NotAssigned("take over the conversation first")
            if action == "opt_out":
                stop = stop_decision(ctx)
                if stop.changes.state is State.STOPPING:  # the desk is talking: no confirmation
                    await self._apply(lease, ctx, replace(stop, replies=()), done=done)
                await self._advance_stop(lease, deadline, done, source="human")
                view = next((w for w in done.writes.values() if w.action is Action.OPT_OUT), None)
                if view is None:
                    raise WriteNotAllowed("the customer has already opted out")
                return view
            kind, body = await self._desk_body(ctx, action, payload, deadline)
            async with self._db.tx() as tx:
                handle = await self._writeback.request(
                    tx, ctx.conv, kind, body, source="human", user_id=user.id
                )
            if isinstance(handle, Refused):
                raise WriteNotAllowed("the write is not allowed", reason=handle.reason)
            result = await self._execute(handle, deadline, done)
            async with self._db.tx() as tx:
                write = await reads.get_write(tx, handle.write_id)
            await self._apply_results(lease, [self._settled(write, result, source="human")], done)
            return done.writes[handle.write_id]

    async def ops_resolved(self, conversation_id: str, user: DeskUser, note: MaskedText) -> None:
        async with self.leases.hold(conversation_id, wait=self._deadline(5.0)) as lease:
            ctx = await self._load(conversation_id)
            changes: dict[str, Any] = {"needs_ops": False, "needs_ops_reason": None}
            if ctx.conv.state is State.HANDED_OVER:
                changes |= {"state": State.CLOSED, "resolved_at": ctx.now}
            decision = Decision(
                changes=ConversationChanges(**changes),
                timeline=(TimelineSpec(TimelineType.OPS_RESOLVED, {"user_id": user.id, "note": note}),),
            )
            await self._apply(lease, ctx, decision, done=_Sent(), source=Source.HUMAN)

    # ------------------------------------------------------------------------------------- the turn

    def _may_open(self, ctx: TurnContext) -> bool:
        conv = ctx.conv
        return (
            conv.state is State.NEW
            and conv.mode is Mode.AGENT
            and not ctx.contact.opted_out
            and self._gate.capabilities(conv.channel).can_initiate
        )

    async def _read_reason(self, ctx: TurnContext, deadline: Deadline) -> ReasonReading:
        """What a reason code that is not one of ours means (SD-58). UNKNOWN when the model cannot
        tell or does not answer: first contact does not wait for it."""
        ndr, known = await self._known_pii(ctx)
        remark = ndr.courier_remark or ""
        if not ndr.reason_code.strip() and not remark.strip():
            return ReasonReading.UNKNOWN
        inp = ReasonInput(
            code=self._masker.mask(ndr.reason_code, known)[0],
            remark=self._masker.mask(remark, known)[0] if remark.strip() else None,
        )
        reading = await self._gateway.read_reason(
            inp, conversation=self._ref(ctx), deadline=self._capped(deadline, LLM_BUDGET_S)
        )
        if not isinstance(reading, ReasonReading):  # a GatewayError
            return ReasonReading.UNKNOWN
        if reading is ReasonReading.COD_NOT_READY and ctx.ndr.payment_mode != "COD":
            return ReasonReading.UNKNOWN  # no cash was due, so its opener would be false (SD-64)
        return reading

    async def _open(
        self, lease: LeaseGrant, ctx: TurnContext, reading: ReasonReading | None, done: _Sent
    ) -> None:
        """``reading``: what the model made of the reason code, or None for one of our own codes."""
        ndr = ctx.ndr
        # SD-74: a lost or damaged parcel goes to ops even when the code names a fixable reason
        if reading is ReasonReading.NOT_FIXABLE or parcel_is_gone(ndr.courier_remark):
            decision = not_fixable_decision(ctx)
        else:
            flow, draft = initial_flow(ndr.reason_code, ndr.courier_remark, ctx.brand)
            order = {
                "awb": ndr.awb,
                "items": ndr.items,
                "address": ndr.address_hint,
                "payment": (ndr.payment_mode, ndr.cod_amount),
            }
            opener = TemplateRef(opener_key(flow, ndr.reason_code), order if flow is Flow.GENERAL else {})
            decision = Decision(
                changes=ConversationChanges(
                    state=State.OPENED,
                    flow=flow,
                    opened_at=ctx.now,
                    language=opener_language(ctx.contact.preferred_language, ctx.brand.languages),
                ),
                draft=draft,
                replies=(ReplySpec((opener,), "opener"),),
                jobs=(self._timer_job(ctx.conv, JobKind.REMINDER, ctx),),
                timeline=(TimelineSpec(TimelineType.CONVERSATION_OPENED, {"flow": flow.value}),),
            )
        if reading is not None:
            changes = decision.changes.model_copy(update={"understood_reason": reading})
            decision = replace(decision, changes=changes)
        await self._apply(lease, ctx, decision, done=done)

    async def _turn(
        self, lease: LeaseGrant, ctx: TurnContext, message: MessageRow, deadline: Deadline, done: _Sent
    ) -> None:
        obs = await self._observe(ctx, message, deadline)
        # STOP is handled the same way during a takeover (SD-32, DEV-006).
        if ctx.conv.mode is Mode.HUMAN and not isinstance(classify(obs), Stop):
            async with self._db.tx() as tx:
                await self._messages.mark_processed(tx, message.id)
            return
        decision = decide(ctx, obs)
        handles = await self._apply(
            lease, ctx, decision, done=done, processed=message.id, language=obs.language
        )
        if handles:
            results = []
            for handle in handles:
                result = await self._execute(handle, deadline, done)
                async with self._db.tx() as tx:
                    write = await reads.get_write(tx, handle.write_id)
                results.append(self._settled(write, result))
            await self._apply_results(lease, results, done)
        await self._advance_stop(lease, deadline, done)

    async def _execute(self, handle: WriteHandle, deadline: Deadline, done: _Sent) -> WriteResult:
        budget = Deadline.after(self._clock, deadline.cap(WRITE_BUDGET_S))
        result = await self._writeback.execute(handle.write_id, deadline=budget, priority=Priority.P0)
        async with self._db.tx() as tx:
            write = await reads.get_write(tx, handle.write_id)
        done.writes[write.id] = WriteStatusView(write.id, write.action, write.status, write.reject_code)
        return result

    async def _apply_results(self, lease: LeaseGrant, results: list[SettledWrite], done: _Sent) -> None:
        ctx = await self._load(lease.conversation_id)
        live = ctx.conv.channel != "eval"
        await self._apply(lease, ctx, decide_after_write(ctx, results, live=live), done=done)

    async def _advance_stop(
        self,
        lease: LeaseGrant,
        deadline: Deadline,
        done: _Sent,
        *,
        source: Literal["agent", "human"] = "agent",
    ) -> None:
        """Opt-out, after any write still in flight (SD-20, SD-46). Does nothing unless STOPPING."""
        ctx = await self._load(lease.conversation_id)
        conv = ctx.conv
        if conv.state is not State.STOPPING:
            return
        eval_channel = conv.channel == "eval"

        async def wait_for_it() -> None:
            if eval_channel:  # no background retry: the desk has to look
                stuck = Decision(
                    changes=ConversationChanges(needs_ops=True, needs_ops_reason="stop_unsettled")
                )
                await self._apply(lease, ctx, stuck, done=done)

        # The TMS refuses every write once the shipment is opted out. Action order puts RTO last.
        for action in Action:
            if action is Action.OPT_OUT or not ctx.writes.active(action):
                continue
            write = ctx.writes.by_action[action]
            handle = WriteHandle(write.id, action, write.idempotency_key, write.status, True)
            if isinstance(await self._execute(handle, deadline, done), Pending):
                await wait_for_it()
                return
        plan = conv.stop_plan or StopPlan(created_at=ctx.now)
        failed = False
        if "opt_out" not in plan.steps_done:
            async with self._db.tx() as tx:
                handle = await self._writeback.request(tx, conv, Action.OPT_OUT, source=source)
            if isinstance(handle, Refused):
                failed = True
            else:
                result = await self._execute(handle, deadline, done)
                if isinstance(result, Pending):
                    await wait_for_it()
                    return
                failed = isinstance(result, (Rejected, Failed))
        async with self._db.tx() as tx:
            earlier = [await reads.get_write(tx, write_id) for write_id in plan.awaiting]
        lost = any(w.status in (WriteStatus.REJECTED, WriteStatus.FAILED) for w in earlier)
        reason = "stop_opt_out_failed" if failed else "stop_write_failed" if lost else None
        if reason is None and conv.needs_ops and left_with_ops(conv):
            reason = conv.needs_ops_reason  # the parcel is still theirs to sort out (SD-64)
        changes: dict[str, Any] = {
            "state": State.CLOSED,
            "outcome": Outcome.OPTED_OUT,
            "resolved_at": ctx.now,
            "stop_plan": plan.model_copy(update={"steps_done": ["opt_out"]}),
            "needs_ops": reason is not None,
            "needs_ops_reason": reason,
        }
        closed = Decision(
            changes=ConversationChanges(**changes),
            timeline=(TimelineSpec(TimelineType.CONVERSATION_CLOSED, {"outcome": "opted_out"}),),
        )
        await self._apply(lease, ctx, closed, done=done)

    # ------------------------------------------------------------------------------------ observing

    async def _observe(self, ctx: TurnContext, message: MessageRow, deadline: Deadline) -> Observation:
        conv = ctx.conv
        text = message.text or ""
        if not text.strip():
            return Observation(now=ctx.now, language=conv.language or Language.EN, non_text=True)
        # A plain yes or no is also read by the rules when a prepaid switch was offered after a booking,
        # which is confirmed while the conversation stays closed (SD-54), and when the general opener
        # asked whether the order is right (SD-59).
        offered = conv.state is State.CLOSED and ctx.draft.proposal is not None
        yes_no = offered or _question(ctx) is Question.ORDER
        rule_state = State.CONFIRMING if yes_no else conv.state
        rule = self._rules.check(text, state=rule_state, flow=conv.flow, language=conv.language)
        understanding: Understanding | None = None
        failed = False
        holds_address = False
        address = None
        pincode = None
        llm_allowed = (
            conv.flow is not Flow.ADDRESS  # address text never reaches the LLM
            and conv.state not in (State.NEW, State.STOPPING)
            and (conv.state is not State.CLOSED or conv.outcome in RESCUED or can_reopen(ctx))
        )
        if isinstance(rule, rule_types.NeedsLLM) and llm_allowed:
            understanding, failed, holds_address = await self._understand(ctx, message, deadline)
        if isinstance(rule, rule_types.AddressText):
            address = parse_address(text, ctx.draft.address)
            if (
                address.pincode_candidate
                and address.pincode_format == "ok"
                and conv.mode is Mode.AGENT
                and conv.state not in (State.CLOSED, State.STOPPING)
            ):
                pincode = await self._check_pincode(
                    conv, address.pincode_candidate, self._capped(deadline, PINCODE_BUDGET_S)
                )
        language = self._reply_language(ctx, text, understanding)
        return Observation(
            now=ctx.now,
            language=language,
            rule=rule,
            understanding=understanding,
            gateway_failed=failed,
            address=address,
            pincode=pincode,
            yes_word=self._rules.has_yes(text),
            holds_address=holds_address,
        )

    def _reply_language(self, ctx: TurnContext, text: str, understanding: Understanding | None) -> Language:
        """SD-25, and SD-71: a language asked for stays while the customer types in Latin letters."""
        script = detect_script(text)
        u = understanding
        if u is not None and u.intent is Intent.LANGUAGE_REQUEST and u.confidence >= MIN_CONFIDENCE:
            if u.wanted_language is not None:
                return u.wanted_language
        if ctx.draft.asked_language is not None and script in (Script.LATIN, Script.NONE):
            return ctx.draft.asked_language
        return derive_language(script, u, text, ctx.conv.language, self._rules)

    async def _understand(
        self, ctx: TurnContext, message: MessageRow, deadline: Deadline
    ) -> tuple[Understanding | None, bool, bool]:
        """The reading, whether the gateway failed, and whether the message holds an address."""
        conv = ctx.conv
        _, known = await self._known_pii(ctx)
        async with self._db.tx() as tx:
            recent = await self._messages.recent_visible(tx, conv.id, 5)
        masked, hidden = self._masker.mask(message.text or "", known)
        holds_address = "[address]" in hidden
        turns = tuple(
            (
                "customer" if m.direction == "in" else "agent",
                self._masker.mask_outbound(m.text, known)
                if m.author == "agent"
                else self._masker.mask(m.text, known)[0],
            )
            for m in recent
            if m.id != message.id and m.text
        )[-4:]
        # CLOSED tells the model that a booking is done, which is not so after an off-topic close.
        open_ = conv.state not in _LLM_STATE or can_reopen(ctx)
        inp = UnderstandInput(
            message=masked,
            recent_turns=turns,
            flow=_LLM_FLOW.get(conv.flow, "generic"),
            state=State.COLLECTING.value if open_ else conv.state.value,
            expecting=_EXPECTING.get(_question(ctx), ()),
            language_hint=conv.language,
        )
        result = await self._gateway.understand(
            inp, conversation=self._ref(ctx), deadline=self._capped(deadline, LLM_BUDGET_S)
        )
        if isinstance(result, GatewayError):
            return None, True, holds_address
        return result, False, holds_address

    async def _known_pii(self, ctx: TurnContext) -> tuple[NdrRow, KnownPII]:
        async with self._db.tx() as tx:
            contact = await self._contacts.get(tx, ctx.contact.id)
            ndr = await self._ndrs.get(tx, ctx.conv.tenant_ref, ctx.conv.ndr_id)
        address = json.loads(ndr.address.reveal(self._crypto))
        return ndr, KnownPII(
            name_tokens=tuple(contact.name.reveal(self._crypto).split()),
            phone=contact.phone.reveal(self._crypto),
            line1=address.get("line1") or "",
            city=address.get("city") or "",
            pincode=address.get("pincode") or "",
            draft_landmark=ctx.draft.address.landmark,
            draft_line1=ctx.draft.address.line1,
            shown_address=ctx.ndr.address_hint,
        )

    async def _check_pincode(self, conv: ConversationRow, pincode: str, deadline: Deadline):
        tms = self._tms.for_eval(conv.id) if conv.channel == "eval" else self._tms.own()
        return await check_pincode(
            pincode, tenant_ref=conv.tenant_ref, tms=tms, cache=self._pincodes, db=self._db, deadline=deadline
        )

    # ----------------------------------------------------------------------------- commit, then send

    async def _apply(
        self,
        lease: LeaseGrant,
        ctx: TurnContext,
        decision: Decision,
        *,
        done: _Sent,
        processed: str | None = None,
        language: Language | None = None,
        source: Source = Source.AGENT,
    ) -> list[WriteHandle]:
        """One transaction for everything the decision asks, then the sends (LLD 05 §3.5)."""
        conv = ctx.conv
        handles: list[WriteHandle] = []
        posted: list[str] = []
        async with self._db.tx() as tx:
            for write in decision.writes:
                handle = await self._writeback.request(
                    tx, conv, write.action, dict(write.payload), source="agent"
                )
                if isinstance(handle, Refused):
                    decision = decide_refused(ctx, handle.reason, write.action)
                    break
                handles.append(handle)
            changes = {name: getattr(decision.changes, name) for name in decision.changes.model_fields_set}
            if decision.draft is not None:
                changes["draft"] = Sealed(blob=self._crypto.seal(decision.draft.model_dump_json()))
            if language is not None:
                changes.setdefault("language", language)
            if decision.replies:
                changes["last_message_at"] = ctx.now
            if changes:
                await self._conversations.commit_fenced(tx, conv.id, lease, ConversationChanges(**changes))
            if changes.get("state") is State.CLOSED and changes.get("outcome") is not Outcome.CLOSED_IN_TMS:
                # SD-55: we are done with this NDR; tms_status still mirrors the TMS
                await self._ndrs.set_handled_by_us(tx, conv.tenant_ref, conv.ndr_id)
            elif conv.outcome in REOPENABLE and changes.get("state") in _REOPENED:
                await self._ndrs.set_handled_by_us(tx, conv.tenant_ref, conv.ndr_id, False)
            if decision.suppress_contact:
                await self._contacts.set_opted_out(tx, ctx.contact.id)
            reply_language = changes.get("language") or conv.language or Language.EN
            for spec in decision.replies:
                posted.append(await self._post(tx, ctx, spec, reply_language))
            for entry in decision.timeline:
                await self._recorder.timeline(
                    tx,
                    tenant_ref=conv.tenant_ref,
                    awb=ctx.ndr.awb,
                    ndr_id=conv.ndr_id,
                    conversation_id=conv.id,
                    type=entry.type,
                    source=source,
                    details=entry.details,
                )
            jobs = list(decision.jobs) + await self._watch_for_silence(tx, ctx, decision, changes)
            if changes.get("state") is State.STOPPING and conv.channel != "eval":
                jobs.append(
                    NewJob(
                        kind=JobKind.STOP_PLAN,
                        priority=Priority.P1,
                        due_at=ctx.now,
                        conversation_id=conv.id,
                        dedupe_key=f"stop_plan:{conv.id}",
                        max_attempts=30,
                    )
                )
            for job in jobs:
                await self._queue.enqueue(tx, job)
            for alert in decision.alerts:
                await self._recorder.raise_alert(tx, AlertKind(alert), {"conversation_id": conv.id})
            if processed is not None:
                await self._messages.mark_processed(tx, processed)
            if changes:
                await self._recorder.notify(
                    tx,
                    ConversationUpdated(conversation_id=conv.id, state=changes.get("state") or conv.state),
                )
        for message_id in posted:  # the gate reads opt-out and mode again (I3)
            await self._gate.send(message_id)
            done.message_ids.append(message_id)
        return handles

    async def _post(self, tx: Tx, ctx: TurnContext, spec: ReplySpec, language: Language) -> str:
        composed = self._composer.compose(
            spec,
            language=language,
            tone=ctx.brand.tone,
            ctx=ComposeContext(
                brand=ctx.ndr.brand,
                item=ctx.ndr.item,
                ops_contact=ctx.brand.ops_contact,
                max_text_chars=self._gate.capabilities(ctx.conv.channel).max_text_chars,
            ),
        )
        message_id = new_ulid()
        await self._messages.insert_outbound(
            tx,
            composed.outbound(
                message_id=message_id,
                conversation_id=ctx.conv.id,
                channel=ctx.conv.channel,
                kind=spec.kind,
            ),
        )
        if composed.blocked:
            await record_guardrail_trip(self._recorder, tx, self._ref(ctx), composed.blocked)
        return message_id

    # ------------------------------------------------------------------------------------- loading

    async def _load(self, conversation_id: str) -> TurnContext:
        async with self._db.tx() as tx:
            try:
                conv = await self._conversations.get(tx, conversation_id)
            except NotFound:
                raise ConversationNotFound("conversation not found") from None
            ndr = await self._ndrs.get(tx, conv.tenant_ref, conv.ndr_id)
            contact = await self._contacts.get(tx, ndr.contact_id)
            opted_out = await self._contacts.get_fresh_opt_out(tx, ndr.contact_id)
            writes = await reads.list_writes(tx, conversation_id)
            superseded = conv.state is State.CLOSED and (
                await self._conversations.get_active_for_ndr(tx, conv.tenant_ref, conv.ndr_id) is not None
            )
        brand = await self._brands.get(ndr.brand)
        draft, unreadable = Draft(), False
        if conv.draft is not None:
            try:
                draft = Draft.model_validate_json(conv.draft.reveal(self._crypto))
            except (CryptoError, ValueError):
                unreadable = True
        if unreadable:
            log.error("turn.draft_unreadable", extra={"conversation_id": conversation_id})
            async with self._db.tx() as tx:
                await self._recorder.raise_alert(
                    tx, AlertKind.DRAFT_UNREADABLE, {"conversation_id": conversation_id}
                )
        address = json.loads(ndr.address.reveal(self._crypto))
        return TurnContext(
            conv=conv,
            ndr=NdrFacts(
                tenant_ref=ndr.tenant_ref,
                ndr_id=ndr.ndr_id,
                awb=ndr.awb,
                brand=ndr.brand,
                reason_code=_reason(ndr.reason_code, conv.understood_reason),
                courier_remark=ndr.courier_remark,
                payment_mode=ndr.payment_mode,
                city=address.get("city") or "",
                item=str(ndr.items[0].get("name") or "order") if ndr.items else "order",
                items=tuple((str(i.get("name") or "order"), i.get("qty") or 1) for i in ndr.items),
                address_hint=address_hint(
                    address.get("line1") or "", address.get("city") or "", address.get("pincode") or ""
                ),
                cod_amount=ndr.cod_amount,
                closed_in_tms=ndr.tms_status == "closed",
            ),
            contact=ContactFacts(
                id=contact.id, opted_out=opted_out, preferred_language=contact.preferred_language
            ),
            brand=brand,
            draft=draft,
            writes=WritesSummary({w.action: w for w in writes}),  # oldest first: the latest wins
            now=self._clock.now(),
            superseded=superseded,
        )

    async def _result(self, conversation_id: str, done: _Sent) -> TurnResult:
        async with self._db.tx() as tx:
            conv = await self._conversations.get(tx, conversation_id)
            outbound = tuple([await self._messages.get(tx, mid) for mid in done.message_ids])
        return TurnResult(conv.state, conv.outcome, outbound, tuple(done.writes.values()))

    # ------------------------------------------------------------------------------------- details

    async def _opener_sent(self, conversation_id: str) -> bool:
        async with self._db.tx() as tx:
            rows = await self._messages.list_for_conversation(tx, conversation_id)
        return any(m.kind == "opener" and m.delivery in ("sent", "delivered", "read") for m in rows)

    async def _watch_for_silence(
        self, tx: Tx, ctx: TurnContext, decision: Decision, changes: Mapping[str, Any]
    ) -> list[NewJob]:
        """SD-78: a question asked after the customer has written starts the wait again."""
        conv = ctx.conv
        asks = changes.get("state", conv.state) in _ASKING and decision.replies
        if not asks or conv.mode is not Mode.AGENT or any(r.kind == "reminder" for r in decision.replies):
            return []
        after = await self._last_inbound(tx, conv.id)
        if after is None:
            return []
        kind = JobKind.REMINDER if conv.reminder_sent_at is None else JobKind.HANDOVER
        return [self._timer_job(conv, kind, ctx, after=after)]

    def _timer_job(
        self, conv: ConversationRow, kind: JobKind, ctx: TurnContext, *, after: str | None = None
    ) -> NewJob:
        s = self._settings
        if conv.channel == "eval":
            delay = s.eval_no_reply_delay  # SD-12
        elif kind is JobKind.REMINDER:
            delay = s.no_reply_reminder_delay
        else:
            delay = s.no_reply_handover_delay
        return NewJob(
            kind=kind,
            priority=Priority.P3,
            due_at=ctx.now + delay,
            conversation_id=conv.id,
            message_id=after,
            dedupe_key=f"{kind.value}:{conv.id}" + (f":{after}" if after else ""),
            max_attempts=6,
        )

    async def _desk_body(
        self, ctx: TurnContext, action: DeskAction, payload: Mapping[str, Any], deadline: Deadline
    ) -> tuple[Action, dict[str, Any]]:
        """The desk's values go through the same checks as the customer's."""
        allowed = ctx.brand.allowed_actions
        if action == "reattempt":
            try:
                day, slot = date.fromisoformat(payload["date"]), Slot(payload["slot"])
            except (KeyError, TypeError, ValueError):
                raise InvalidAction("a date and a slot are needed") from None
            checked = validate_concrete(day, slot, ctx.now)
            if isinstance(checked, DateRejected):
                raise InvalidAction("that date cannot be booked", date=checked.reason)
            self._require(action, allowed)
            return Action.REATTEMPT, {"date": day.isoformat(), "slot": slot.value}
        if action == "prepaid":
            self._require(action, allowed)
            return Action.PAYMENT_MODE, {}
        if action == "rto":
            reason = payload.get("reason")
            if reason not in RTO_REASON.values():
                reason = RTO_REASON["customer_cancel"]
            return Action.RTO, {"reason": reason}
        if action == "address":
            self._require(action, allowed)
            line1 = str(payload.get("line1") or "").strip()
            landmark = str(payload.get("landmark") or "").strip()
            pincode, format_ = pincode_format(str(payload.get("pincode") or ""))
            if not line1 or not landmark or format_ != "ok":
                raise InvalidAction("line1, landmark and a 6-digit pincode are needed")
            checked = await self._check_pincode(ctx.conv, pincode, self._capped(deadline, PINCODE_BUDGET_S))
            if not isinstance(checked, Serviceable):
                raise InvalidAction("that pincode cannot be used", pincode=type(checked).__name__)
            city = str(payload.get("city") or "").strip() or ctx.ndr.city
            return Action.ADDRESS, {"line1": line1, "landmark": landmark, "city": city, "pincode": pincode}
        raise InvalidAction("unknown action")

    @staticmethod
    def _require(fix: str, allowed: frozenset[str]) -> None:
        if fix not in allowed:
            raise InvalidAction("the brand does not allow this action")

    def _unapplied(self, ctx: TurnContext) -> list[SettledWrite]:
        """The writes that a conversation still in WRITING was waiting for, once the TMS took them."""
        rows = [w for a, w in ctx.writes.by_action.items() if a is not Action.OPT_OUT]
        if ctx.conv.state is not State.WRITING or not rows:
            return []
        asked_at = max(w.created_at for w in rows)  # writes of one turn share their time
        return [
            self._settled(w, _stored(w))
            for w in rows
            if w.created_at == asked_at and ctx.writes.applied(w.action)
        ]

    def _settled(self, write: WriteRow, result: WriteResult, source: str | None = None) -> SettledWrite:
        body = reads.write_body(write, self._crypto).model_dump(mode="json")
        return SettledWrite(write.action, result, source or write.source, body)

    def _ref(self, ctx: TurnContext) -> ConversationRef:
        return ConversationRef(ctx.conv.id, ctx.conv.tenant_ref, ctx.conv.ndr_id, ctx.ndr.awb)

    def _deadline(self, seconds: float) -> Deadline:
        return Deadline.after(self._clock, seconds)

    def _capped(self, deadline: Deadline, seconds: float) -> Deadline:
        return Deadline.after(self._clock, deadline.cap(seconds))


def _reason(code: str, understood: ReasonReading | None) -> ReasonCode | None:
    """The TMS stores any text as the reason code (SD-58). None: not one of ours, and not understood."""
    return known_reason(code) or (understood.reason if understood else None)


def _question(ctx: TurnContext) -> Question:
    """What the customer was asked last."""
    if ctx.draft.proposal is not None:
        return Question.CONFIRM
    return ctx.draft.question or FIRST_QUESTION[ctx.conv.flow]


def _stored(write: WriteRow) -> WriteResult | None:
    """The result of a final write; None while it is still open."""
    match write.status.value:
        case "confirmed":
            return Confirmed(write.replayed)
        case "reconciled":
            return Reconciled()
        case "rejected":
            return Rejected(write.reject_code or "UNKNOWN")
        case "failed":
            return Failed()
    return None
