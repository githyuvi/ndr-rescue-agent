"""The conversation rules (LLD 05 §3.7 to §3.9). Pure: no I/O, and time comes from the input.

``decide`` turns one observed customer message into a Decision; ``decide_after_write`` does the same
for the result of a TMS write. Rules for state and signal pairs that the design leaves open follow
DEV-011: a signal naming another allowed fix switches to it, anything else asks again and counts a try.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from typing import Any

from app.conversation.flows import FIRST_QUESTION, FIX_FLOW, OFFER, OUTCOME, RESCUED
from app.conversation.types import (
    MAX_TRIES,
    OFF_TOPIC,
    Abuse,
    AddressGiven,
    AddressOk,
    AlreadyReceived,
    AskWhy,
    Bereaved,
    CallbackRequest,
    Cancel,
    CancelProposal,
    ChangeBooking,
    Decision,
    Discount,
    LanguageRequest,
    No,
    NonText,
    Observation,
    OffTopic,
    OtherRequest,
    PrepaidAccept,
    PrepaidDecline,
    PrepaidProposal,
    Question,
    Reason,
    ReattemptProposal,
    Redeliver,
    Schedule,
    SettledWrite,
    Sig,
    Stop,
    TurnContext,
    Unclear,
    WriteRequest,
    WrongNumber,
    Yes,
)
from app.core.enums import (
    Action,
    AlertKind,
    Flow,
    HandoverReason,
    Outcome,
    ReasonCode,
    Slot,
    State,
    TimelineType,
)
from app.core.records import ConversationChanges, ConversationRow, StopPlan, TimelineSpec
from app.core.replies import ReplyKind, ReplySpec, TemplateRef
from app.core.writes import Confirmed, Failed, Pending, Reconciled, RefusalReason, Rejected, WriteResult
from app.domain.address import AddressProposal
from app.domain.dates import (
    RTO_REASON,
    CalendarDay,
    DayExpr,
    resolve_day,
    valid_dates,
    validate_concrete,
)
from app.domain.dates import (
    Rejected as DateRejected,
)
from app.domain.pincode import BadFormat, CheckUnavailable, NotServiceable
from app.understanding import rules
from app.understanding.schema import Also, Intent
from app.understanding.schema import RefusalReason as Why

MIN_CONFIDENCE = 0.5
MAX_OFF_TOPIC = 3  # in a row (SD-61)


class NoTransition(Exception):
    """The table has no branch for this pair. A bug: the job retries, then goes dead with an alert."""


# ------------------------------------------------------------------------------------------ classify


def map_clock(clock_time: str | None) -> Slot | None:
    """ "HH:MM" to a slot: before 12:00 morning, to 15:59 afternoon, later evening."""
    if not clock_time:
        return None
    hour = int(clock_time[:2])
    return Slot.MORNING if hour < 12 else Slot.AFTERNOON if hour < 16 else Slot.EVENING


def _said_when(obs: Observation) -> tuple[DayExpr | None, Slot | None]:
    s = obs.understanding.schedule if obs.understanding else None
    return (None, None) if s is None else (s.day, s.slot or map_clock(s.clock_time))


def classify(obs: Observation) -> Sig:
    match obs.rule:
        case rules.Stop():
            return Stop()
        case rules.Abuse():
            return Abuse()
        case rules.CallbackRequest():
            return CallbackRequest()
        case rules.Cancel():
            return Cancel()
        case rules.Discount():
            return Discount()
        case rules.AddressOk():
            return AddressOk()
        case rules.Yes():
            return Yes()
        case rules.No():
            return No()
        case rules.AddressText():
            return AddressGiven()
    if obs.non_text:
        return NonText()
    u = obs.understanding
    if u is None or u.confidence < MIN_CONFIDENCE:
        return Unclear()
    match u.intent:
        case Intent.STOP:
            return Stop()
        case Intent.CALLBACK_REQUEST:
            return CallbackRequest()
        case Intent.ABUSE:
            return Abuse()
        case Intent.CANCEL_ORDER | Intent.NOT_ORDERED:
            return Cancel(not_ordered=u.intent is Intent.NOT_ORDERED)
        case Intent.DISCOUNT_OR_REFUND:
            return Discount()
        case Intent.CHANGE_BOOKING:
            return ChangeBooking()
        case Intent.WRONG_NUMBER:
            return WrongNumber()
        case Intent.ASK_WHY:
            return AskWhy()
        case Intent.OTHER_REQUEST:
            return OtherRequest()
        case Intent.OFF_TOPIC:
            return OffTopic()
        case Intent.BEREAVEMENT:
            return Bereaved()
        case Intent.ALREADY_RECEIVED:
            return AlreadyReceived()
        case Intent.LANGUAGE_REQUEST:
            # SD-71: for a language that is not one of ours, as for any request we cannot handle
            return LanguageRequest() if u.wanted_language else OtherRequest()
        case Intent.CONFIRM_YES:
            return Yes()
        case Intent.CONFIRM_NO:
            return No()
        case Intent.SCHEDULE:
            day, slot = _said_when(obs)
            return Schedule(day, slot) if day or slot else Redeliver()
        case Intent.ACCEPT_PREPAID:
            return PrepaidAccept()
        case Intent.DECLINE_PREPAID:
            return PrepaidDecline()
        case Intent.GIVE_REASON:
            return Reason(u.refusal_reason) if u.refusal_reason else Unclear()
    return Unclear()


# ---------------------------------------------------------------------------------------- the builder


_WITH_CONTACT = (
    "abuse_close",
    "off_topic_close",
    "handover_notice",
    "booking_stands",
    "rto_override",
    "condolence",
    "received_notice",
)


def left_with_ops(conv: ConversationRow) -> bool:
    """SD-63: handed over for a reason that only ops can settle, so the agent never speaks again.

    A wrong number stays wrong whatever the desk does next. A parcel that could not be delivered at
    all becomes an ordinary order again once the desk has closed the conversation with a booking.
    """
    if conv.outcome_reason == HandoverReason.WRONG_NUMBER.value:
        return True
    return conv.outcome_reason == HandoverReason.NOT_FIXABLE.value and conv.state is not State.CLOSED


class _Turn:
    """Collects the changes of one decision, starting from the context."""

    def __init__(self, ctx: TurnContext) -> None:
        self.ctx = ctx
        conv = ctx.conv
        self.state = conv.state
        self.flow = conv.flow
        self.draft = ctx.draft
        self.tries = dict(conv.tries)
        self.declined = tuple(conv.declined)
        self.changes: dict[str, Any] = {}
        self.parts: list[TemplateRef] = []
        self.kind: ReplyKind = "reply"
        self.writes: list[WriteRequest] = []
        self.timeline: list[TimelineSpec] = []
        self.suppress = False
        self.alerts: list[AlertKind] = []

    # --- small steps ---

    def set(self, **changes: Any) -> None:
        self.changes.update(changes)
        self.state = changes.get("state", self.state)

    def event(self, type: TimelineType, **details: Any) -> None:
        self.timeline.append(TimelineSpec(type, details or None))

    def say(self, key: str, **values: Any) -> None:
        if key in _WITH_CONTACT:
            values.setdefault("ops_contact", self.ctx.brand.ops_contact)
        self.parts.append(TemplateRef(key, values))

    def update(self, **fields: Any) -> None:
        self.draft = self.draft.model_copy(update=fields)

    def switch(self, flow: Flow) -> None:
        """Another fix: what was being collected for the old one is dropped."""
        self.flow = flow
        self.update(question=FIRST_QUESTION[flow], day=None, slot=None, proposal=None)

    def allowed(self, fix: str) -> bool:
        return fix in self.ctx.brand.allowed_actions

    def done(self) -> Decision:
        conv = self.ctx.conv
        changes = dict(self.changes)
        if self.flow != conv.flow:
            changes["flow"] = self.flow
        if self.tries != conv.tries:
            changes["tries"] = self.tries
        if self.declined != tuple(conv.declined):
            changes["declined"] = self.declined
        return Decision(
            changes=ConversationChanges(**changes),
            draft=None if self.draft == self.ctx.draft else self.draft,
            replies=(ReplySpec(tuple(self.parts), self.kind),) if self.parts else (),
            writes=tuple(self.writes),
            timeline=tuple(self.timeline),
            suppress_contact=self.suppress,
            alerts=tuple(self.alerts),
        )

    # --- asking ---

    def ask(self, question: Question, key: str | None = None, **values: Any) -> None:
        self.update(question=question)
        self.set(state=State.COLLECTING)
        if key:
            self.say(key, **values)
        else:
            self._question_template(question)

    def _question_template(self, question: Question) -> None:
        match question:
            case Question.DAY:
                self.say("ask_day")
            case Question.SLOT:
                self.say("ask_slot")
            case Question.ADDRESS:
                self.say("ask_address")
            case Question.PINCODE:
                self.say("ask_address_missing", missing=("pincode",))
            case Question.ACCEPTANCE:
                self.say("offer_prepaid")
            case Question.REASON:
                self.say("ask_refusal_reason")
            case Question.OPTIONS:
                self.say("refusal_options", options=(*self.fixes(), "cancel"))
            case Question.ORDER:
                self.say("ask_order")
            case Question.WHAT_WRONG:
                self.say("ask_what_wrong")
            case Question.WHOSE:
                self.say("ask_whose")
            case Question.CONFIRM:
                self._confirm_template()

    def can_prepay(self) -> bool:
        return self.allowed("prepaid") and self.ctx.ndr.payment_mode == "COD"

    def fixes(self) -> tuple[str, ...]:
        """What this order and its brand allow."""
        possible = {
            "reattempt": self.allowed("reattempt"),
            "address": self.allowed("address"),
            "prepaid": self.can_prepay(),
        }
        return tuple(fix for fix, allowed in possible.items() if allowed)

    def _confirm_template(self) -> None:
        match self.draft.proposal:
            case ReattemptProposal(date=day, slot=slot):
                self.say("confirm_reattempt", date=day, slot=slot)
            case AddressProposal() as proposal:
                self.say("confirm_address", address=proposal)
            case PrepaidProposal():
                self.say("confirm_prepaid")
            case CancelProposal():
                self.say("confirm_cancel")
            case None:
                first = FIRST_QUESTION[self.flow]
                if first is Question.CONFIRM:
                    self.say("ask_refusal_reason")
                else:
                    self.ask(first)

    def current_question(self) -> Question:
        if self.draft.proposal is not None and self.state is State.CONFIRMING:
            return Question.CONFIRM
        return self.draft.question or FIRST_QUESTION[self.flow]

    def count_try(self, question: Question) -> bool:
        """True when that was the last one: the conversation has been handed over."""
        self.tries[question.value] = self.tries.get(question.value, 0) + 1
        if self.tries[question.value] < MAX_TRIES:
            return False
        self.handover(HandoverReason.TRIES_EXHAUSTED)
        return True

    def ask_current(self, prefix: str) -> None:
        """Ask again without counting a try."""
        question = self.current_question()
        self.say(prefix)
        if question is Question.CONFIRM:
            self._confirm_template()
        else:
            self.ask(question)

    def ask_again(self, *prefix: str) -> None:
        question = self.current_question()
        for key in prefix:
            self.say(key)
        if self.count_try(question):
            return
        if question is Question.CONFIRM:
            self.set(state=State.CONFIRMING)
            self._confirm_template()
        else:
            self.ask(question)

    # --- ending ---

    def handover(self, reason: HandoverReason, notice: str | None = None) -> None:
        """``notice``: said instead of the usual message of this hand-over."""
        conv = self.ctx.conv
        self.set(
            state=State.HANDED_OVER,
            outcome=Outcome.HANDED_OVER,
            # a desk write that failed must not let the agent back in (SD-63)
            outcome_reason=conv.outcome_reason if left_with_ops(conv) else reason.value,
            needs_ops=True,
            needs_ops_reason=reason.value,
        )
        self.event(TimelineType.HANDED_OVER, reason=reason.value)
        if reason in (HandoverReason.NO_REPLY, HandoverReason.NOT_FIXABLE):
            return
        self.kind = "handover"
        if notice:
            self.say(notice)
            return
        match reason:
            case HandoverReason.CHANGE_REQUEST:
                self.say("booking_stands")
            case HandoverReason.WRONG_NUMBER:
                self.say("wrong_number_notice")
            case _:
                self.say("handover_notice")

    def close(self, outcome: Outcome, *, reason: str | None = None) -> None:
        self.set(state=State.CLOSED, outcome=outcome, resolved_at=self.ctx.now)
        if reason:
            self.set(outcome_reason=reason)
        self.event(TimelineType.CONVERSATION_CLOSED, outcome=outcome.value)

    def needs_ops(self, reason: str) -> None:
        self.set(needs_ops=True, needs_ops_reason=reason)

    # --- the fixes ---

    def propose(self, proposal: Any) -> None:
        self.update(proposal=proposal, question=Question.CONFIRM)
        self.set(state=State.CONFIRMING)
        self._confirm_template()
        self.event(TimelineType.CONFIRM_REQUESTED, kind=proposal.kind)

    def confirm_cancel(self, not_ordered: bool) -> None:
        """Never straight to RTO (SD-04)."""
        self.switch(Flow.CANCEL)
        self.propose(CancelProposal(cause="not_ordered" if not_ordered else "customer_cancel"))

    def write(self, action: Action, payload: dict[str, Any]) -> None:
        self.set(state=State.WRITING)
        self.writes.append(WriteRequest(action, payload))
        self.event(TimelineType.CONFIRMED, action=action.value)

    def fallback(self, declined: str) -> None:
        """SD-22a: the next fix that is allowed and not yet declined; cancel is always last."""
        self.declined = (*self.declined, declined) if declined not in self.declined else self.declined
        ndr = self.ctx.ndr
        candidates = ["reattempt"]
        if ndr.payment_mode == "COD":
            candidates.append("prepaid")
        if ndr.reason_code in (ReasonCode.ADDRESS_ISSUE, None):  # unknown: it may be the address
            candidates.append("address")
        for fix in candidates:
            if self.allowed(fix) and fix not in self.declined:
                self.switch(FIX_FLOW[fix])
                self.ask(FIRST_QUESTION[FIX_FLOW[fix]], OFFER[fix])
                return
        if "cancel" not in self.declined:
            self.confirm_cancel(not_ordered=False)
        else:
            self.handover(HandoverReason.NO_ALLOWED_ACTION)


# ------------------------------------------------------------------------------------------- decide


def not_fixable_decision(ctx: TurnContext) -> Decision:
    """First contact for a reason the customer cannot fix: straight to ops, without a message (SD-60)."""
    t = _Turn(ctx)
    t.switch(Flow.GENERAL)  # no flow of a fix fits
    t.handover(HandoverReason.NOT_FIXABLE)
    return t.done()


def no_reply_decision() -> Decision:
    """SD-12, SD-78: to ops, without a message to the customer."""
    return Decision(
        changes=ConversationChanges(
            state=State.HANDED_OVER,
            outcome=Outcome.HANDED_OVER,
            outcome_reason=HandoverReason.NO_REPLY.value,
            needs_ops=True,
            needs_ops_reason=HandoverReason.NO_REPLY.value,
        ),
        timeline=(TimelineSpec(TimelineType.HANDED_OVER, {"reason": HandoverReason.NO_REPLY.value}),),
    )


def reminder_decision(ctx: TurnContext) -> Decision:
    """SD-78: the reminder repeats the open question, so that a "yes" after it answers what was asked."""
    t = _Turn(ctx)
    state, question = t.state, t.current_question()
    t.say("reminder")
    if question is Question.CONFIRM:
        t._confirm_template()
    else:
        t._question_template(question)
    t.kind = "reminder"
    t.set(state=state, reminder_sent_at=ctx.now)
    return t.done()


def stop_decision(ctx: TurnContext) -> Decision:
    """STOP opts out, confirms once, and writes nothing else (SD-41)."""
    conv = ctx.conv
    stopped = conv.state is State.CLOSED and conv.outcome is Outcome.OPTED_OUT
    if conv.state is State.STOPPING or stopped:
        return Decision()
    t = _Turn(ctx)
    pending = [a for a in Action if a is not Action.OPT_OUT and ctx.writes.active(a)]
    awaiting = [ctx.writes.by_action[a].id for a in pending]
    if ctx.superseded:
        # Only one conversation of an NDR can be active, so this one cannot run the STOP plan. We stop
        # writing to the contact at once, and the desk makes the TMS opt-out.
        t.set(outcome=Outcome.OPTED_OUT)
        t.needs_ops("stop_opt_out_failed")
    else:
        t.set(state=State.STOPPING, stop_plan=StopPlan(created_at=ctx.now, awaiting=awaiting))
    t.update(proposal=None)
    t.suppress = True
    t.kind = "stop_confirm"
    t.say("stop_confirm")
    t.event(TimelineType.OPTED_OUT)
    return t.done()


def _doubtful_yes(ctx: TurnContext, obs: Observation, sig: Sig) -> Sig:
    """No write without a yes. The model can read a yes into a repeated day or into a new address: with
    no word for yes in the message, such a reading is not trusted and we ask again (LLD 05 §3.8)."""
    proposal = ctx.draft.proposal
    if not isinstance(sig, Yes) or obs.yes_word or proposal is None:
        return sig
    day, slot = _said_when(obs)
    if isinstance(proposal, ReattemptProposal) and (day or slot):
        return Schedule(day, slot)
    return Unclear() if obs.holds_address else sig


def _also(obs: Observation) -> Also | None:
    u = obs.understanding
    return u.also if u is not None and u.confidence >= MIN_CONFIDENCE else None


def _with_prepaid(obs: Observation, sig: Sig) -> Sig:
    """A day and online payment in one message: the day comes first (SD-70)."""
    day, slot = _said_when(obs)
    if _also(obs) is Also.PREPAID and isinstance(sig, PrepaidAccept) and (day or slot):
        return Schedule(day, slot)
    return sig


def _heard(t: _Turn, obs: Observation) -> None:
    """What holds for the rest of the chat: who is writing (SD-66)."""
    u = obs.understanding
    if u is not None and u.confidence >= MIN_CONFIDENCE and u.by_other:
        t.update(by_other=True)


def _not_theirs(t: _Turn, sig: Sig, obs: Observation) -> bool:
    """SD-66: somebody else may book a new delivery day and nothing more."""
    if not t.draft.by_other:
        return False
    if isinstance(sig, (Cancel, PrepaidAccept, AddressGiven)):
        return True
    if isinstance(sig, Reason):
        return sig.reason in (Why.ADDRESS_WRONG, Why.NOT_ORDERED, Why.NO_CASH)
    confirms = isinstance(sig, Yes) and t.state is State.CONFIRMING
    if confirms and not isinstance(t.draft.proposal, (ReattemptProposal, type(None))):
        return True
    return _also(obs) is Also.NEW_ADDRESS


def decide(ctx: TurnContext, obs: Observation) -> Decision:
    sig = _with_prepaid(obs, _doubtful_yes(ctx, obs, classify(obs)))
    state = ctx.conv.state
    if isinstance(sig, Stop):
        return stop_decision(ctx)
    if state is State.NEW:  # nothing has been said to the customer yet
        return Decision()
    if left_with_ops(ctx.conv) or ctx.draft.deceased:
        return _flag_abuse(ctx).done() if isinstance(sig, Abuse) else Decision()
    if isinstance(sig, Abuse):
        return _abuse(ctx)
    if isinstance(sig, CallbackRequest):
        return _callback(ctx)
    if isinstance(sig, Bereaved):
        return _bereaved(ctx)
    if state is State.CLOSED:
        return _closed(ctx, obs, sig)
    if state is State.STOPPING:
        return Decision()
    t = _Turn(ctx)
    if not isinstance(sig, OffTopic):
        t.tries.pop(OFF_TOPIC, None)  # only messages in a row count
    if state is State.WRITING:
        t.say("write_pending_notice")
        return t.done()
    if state is State.HANDED_OVER:
        if ctx.conv.outcome_reason == HandoverReason.WRITE_UNRESOLVED.value and ctx.writes.any_active():
            t.say("write_pending_notice")
            return t.done()
        _resume(t)
    elif state in (State.OPENED, State.REMINDED):
        t.set(state=State.COLLECTING)
    _handle(t, sig, obs)
    return t.done()


def _handle(t: _Turn, sig: Sig, obs: Observation) -> None:
    """The interrupts, then the flow. The conversation is open."""
    _heard(t, obs)
    if _not_theirs(t, sig, obs):
        t.update(proposal=None)
        t.handover(HandoverReason.OTHER_REQUEST)
        return
    if _also(obs) is Also.NEW_ADDRESS and isinstance(sig, (Schedule, Reason, Redeliver, ChangeBooking)):
        _address_instead_of_day(t)
        return
    if isinstance(sig, Schedule):
        if _also(obs) is Also.PREPAID:
            if t.draft.by_other:  # the switch is not theirs to decide (SD-66)
                t.needs_ops(HandoverReason.OTHER_REQUEST.value)
            else:
                t.update(wants_prepaid=True)
        elif _also(obs) is Also.OTHER_PARCEL:
            t.say("other_parcel_notice")  # SD-75
    match sig:
        case WrongNumber():
            t.handover(HandoverReason.WRONG_NUMBER)
        case OtherRequest():
            t.handover(HandoverReason.OTHER_REQUEST)
        case AlreadyReceived():  # SD-73: nothing is written, ops corrects the TMS
            t.update(proposal=None)
            t.handover(HandoverReason.OTHER_REQUEST, "received_notice")
        case LanguageRequest():
            _ask_in_language(t, obs)
        case AskWhy():
            _ask_why(t, obs)
        case Cancel(not_ordered=not_ordered):
            if t.state is State.CONFIRMING and isinstance(t.draft.proposal, CancelProposal):
                t.ask_again()
            elif not_ordered:
                _not_ordered(t)
            elif t.current_question() is Question.WHOSE:  # a stranger must not cancel it (SD-62)
                t.ask_again("clarify")
            else:
                t.confirm_cancel(not_ordered=False)
        case Discount():
            day, slot = _said_when(obs)
            if day or slot:
                t.say("decline_discount")
                _FLOWS[t.flow](t, Schedule(day, slot), obs)
            else:
                _decline_discount(t)
        case OffTopic():
            _off_topic(t)
        case NonText():
            t.ask_current("ask_text_only")
        case ChangeBooking():
            day, slot = _said_when(obs)
            if day or slot:
                _FLOWS[t.flow](t, Schedule(day, slot), obs)
            else:
                t.ask_again("clarify")
        case Unclear():
            t.ask_again("clarify")
        case Redeliver() if t.flow is not Flow.GENERAL:  # it answers no question of the other flows
            t.ask_again("clarify")
        case _:
            _FLOWS[t.flow](t, sig, obs)


def _address_instead_of_day(t: _Turn) -> None:
    """SD-70: with a day and an address, the address is changed and the TMS plans the day (SD-11)."""
    if not t.allowed("address"):
        t.handover(HandoverReason.OTHER_REQUEST)
        return
    t.say("day_not_chosen")
    if t.flow is not Flow.ADDRESS:
        t.switch(Flow.ADDRESS)
    t.ask(Question.ADDRESS)


def _ask_in_language(t: _Turn, obs: Observation) -> None:
    """SD-71: the same question again, in the language asked for. Asking for it once costs no try."""
    wanted = obs.understanding.wanted_language
    if t.draft.asked_language is wanted:
        t.ask_again()
        return
    t.update(asked_language=wanted)
    question = t.current_question()
    if question is Question.CONFIRM:
        t._confirm_template()
    else:
        t.ask(question)


def _bereaved(ctx: TurnContext) -> Decision:
    """SD-67: one short kind message, then ops. Nothing is written, and the agent says no more."""
    conv = ctx.conv
    closed = conv.state is State.CLOSED
    silent = closed and conv.outcome not in RESCUED and not can_reopen(ctx)
    if silent or conv.state is State.STOPPING:
        return Decision()
    t = _Turn(ctx)
    t.tries.pop(OFF_TOPIC, None)
    if can_reopen(ctx):
        _reopen(t)
    t.update(deceased=True, proposal=None, wants_prepaid=False)
    reason = HandoverReason.OTHER_REQUEST
    if t.state in (State.CLOSED, State.WRITING, State.HANDED_OVER):
        t.needs_ops(reason.value)
        t.say("condolence")
    else:
        t.handover(reason, "condolence")
    return t.done()


def _off_topic(t: _Turn) -> None:
    """SD-61: steer back twice, then close. It costs no try of the question."""
    t.tries[OFF_TOPIC] = t.tries.get(OFF_TOPIC, 0) + 1
    if t.tries[OFF_TOPIC] < MAX_OFF_TOPIC:
        t.ask_current("steer_back")
        return
    t.say("off_topic_close")
    t.update(proposal=None)
    t.set(needs_ops=False, needs_ops_reason=None)
    t.close(Outcome.OFF_TOPIC_CLOSED)


def _ask_why(t: _Turn, obs: Observation) -> None:
    """SD-62: when we do not know the cause, say so, and offer a new delivery. Never invent one."""
    unknown = t.ctx.ndr.reason_code is None
    day, slot = _said_when(obs)
    if day or slot:
        if unknown:
            t.say("no_clear_reason")
        _FLOWS[t.flow](t, Schedule(day, slot), obs)
    elif not unknown:
        t.ask_again("clarify")
    elif t.flow is Flow.RESCHEDULE:
        t.ask_again("no_clear_reason")
    elif t.allowed("reattempt"):
        t.say("no_clear_reason")
        t.switch(Flow.RESCHEDULE)
        t.ask(Question.DAY, "offer_reattempt")
    else:
        t.say("no_clear_reason")
        if t.flow is not Flow.GENERAL:
            t.switch(Flow.GENERAL)
        _ask_options(t)


def _not_ordered(t: _Turn) -> None:
    """SD-04. While the reason is unknown the opener may have reached a stranger, who must not cancel
    somebody's order, so first ask which it is (SD-62)."""
    asked = t.flow is Flow.CANCEL or t.current_question() is Question.WHOSE
    if t.state is State.CONFIRMING and t.draft.proposal == CancelProposal(cause="not_ordered"):
        t.ask_again()
    elif t.ctx.ndr.reason_code is None and not asked:
        t.switch(Flow.GENERAL)
        t.ask(Question.WHOSE)
    else:
        t.confirm_cancel(not_ordered=True)


def _ask_options(t: _Turn) -> None:
    """The same list again counts a try, so that it is not repeated for ever."""
    if t.current_question() is Question.OPTIONS:
        t.ask_again()
    elif t.flow is Flow.GENERAL and not t.fixes():  # do not push the customer to cancel
        t.handover(HandoverReason.NO_ALLOWED_ACTION)
    else:
        t.ask(Question.OPTIONS)


_OPEN_QUESTIONS = (
    Question.ACCEPTANCE,
    Question.REASON,
    Question.OPTIONS,
    Question.ORDER,
    Question.WHAT_WRONG,
)


def _decline_discount(t: _Turn) -> None:
    """Refuse, and offer a re-attempt or a return (requirements §3). A day question already offers the
    re-attempt; where the question was about payment, the reason or the order, the options replace it."""
    question = t.current_question()
    if question not in _OPEN_QUESTIONS:
        t.ask_again("decline_discount")
        return
    t.say("decline_discount")
    if not t.count_try(question):
        fixes = (("reattempt", t.allowed("reattempt")), ("prepaid", t.can_prepay()))
        options = (*(name for name, open_ in fixes if open_), "cancel")
        t.ask(Question.OPTIONS, "refusal_options", options=options)


def _resume(t: _Turn) -> None:
    """SD-22(c): a late reply after a handover. A takeover never reaches the rules."""
    t.tries = {}
    t.set(outcome=None, outcome_reason=None, needs_ops=False, needs_ops_reason=None)
    t.set(state=State.CONFIRMING if t.draft.proposal is not None else State.COLLECTING)
    t.event(TimelineType.CONVERSATION_RESUMED)


def _reopen(t: _Turn) -> None:
    """SD-63: after an off-topic close. The proposal went with the close, and so did its question."""
    t.tries = {}
    t.set(state=State.COLLECTING, outcome=None, outcome_reason=None, resolved_at=None)
    if t.flow is Flow.CANCEL:
        t.switch(Flow.GENERAL if t.ctx.ndr.reason_code is None else Flow.REFUSAL)
        t.update(question=Question.OPTIONS)
    elif t.draft.question is Question.CONFIRM:
        t.update(question=FIRST_QUESTION[t.flow])
    t.event(TimelineType.CONVERSATION_RESUMED)


def _flag_abuse(ctx: TurnContext) -> _Turn:
    t = _Turn(ctx)
    t.set(abuse_flag=True)
    t.event(TimelineType.ABUSE_FLAGGED)
    return t


def _abuse(ctx: TurnContext) -> Decision:
    t = _flag_abuse(ctx)
    match ctx.conv.state:
        case State.CLOSED | State.STOPPING:  # SD-13: the outcome stays; STOP must finish
            return t.done()
        case State.WRITING:  # the confirmed write is still applied
            t.say("write_pending_notice")
            return t.done()
    t.say("abuse_close")
    t.update(proposal=None)
    t.set(needs_ops=False, needs_ops_reason=None)
    t.close(Outcome.ABUSE_CLOSED)
    return t.done()


def _callback(ctx: TurnContext) -> Decision:
    """ "Call me instead" goes to the desk and is never an opt-out (SD-34)."""
    t = _Turn(ctx)
    reason = HandoverReason.CALLBACK_REQUEST
    match ctx.conv.state:
        case State.STOPPING:
            return Decision()
        case State.CLOSED:
            if ctx.conv.outcome in RESCUED:
                t.needs_ops(reason.value)
            elif can_reopen(ctx):
                _reopen(t)
                t.handover(reason)
        case State.WRITING:
            t.needs_ops(reason.value)
            t.say("write_pending_notice")
        case State.HANDED_OVER:
            t.needs_ops(reason.value)
            t.say("handover_notice")
        case _:
            t.handover(reason)
    return t.done()


REOPENABLE = (Outcome.OFF_TOPIC_CLOSED, Outcome.ABUSE_CLOSED)


def can_reopen(ctx: TurnContext) -> bool:
    """SD-63, SD-76. Not when the NDR is over at the TMS or another conversation has taken it on."""
    conv = ctx.conv
    closed = conv.state is State.CLOSED and conv.outcome in REOPENABLE
    return closed and not ctx.superseded and not ctx.ndr.closed_in_tms


def _after_polite_close(ctx: TurnContext, obs: Observation, sig: Sig) -> Decision:
    """SD-63, SD-76: a message about the delivery reopens the conversation. Anything else gets no answer."""
    day, slot = _said_when(obs)
    if isinstance(sig, (Yes, No)) and (day or slot):
        sig = Schedule(day, slot)
    silent = isinstance(sig, (OffTopic, Unclear, NonText, Yes, No, LanguageRequest))
    if silent or (isinstance(sig, Discount) and not (day or slot)) or not can_reopen(ctx):
        return Decision()
    t = _Turn(ctx)
    _reopen(t)
    _handle(t, sig, obs)
    return t.done()


def _closed(ctx: TurnContext, obs: Observation, sig: Sig) -> Decision:
    """D11: after a rescue, a change request is told the booking stands. After a close for abuse or
    off-topic messages the conversation can go on. Otherwise silence."""
    if ctx.conv.outcome in REOPENABLE:
        return _after_polite_close(ctx, obs, sig)
    if ctx.conv.outcome not in RESCUED:
        return Decision()
    if ctx.conv.outcome is Outcome.RESCUED_REATTEMPT:
        return _after_booking(ctx, obs, sig)
    new_address = (
        isinstance(sig, AddressGiven)
        and ctx.conv.outcome is Outcome.RESCUED_ADDRESS
        and obs.address is not None
        and bool(obs.address.added)
    )
    if not (isinstance(sig, _CHANGES) or _unread_address(obs, sig) or new_address):
        return Decision()
    t = _Turn(ctx)
    _heard(t, obs)
    _say_it_stands(t, sig)
    return t.done()


def _say_it_stands(t: _Turn, sig: Sig) -> None:
    t.say("received_notice" if isinstance(sig, AlreadyReceived) else "booking_stands")
    t.needs_ops(HandoverReason.CHANGE_REQUEST.value)


# After a rescue, anything the customer asks for is a request for ops.
_CHANGES = (ChangeBooking, Cancel, Schedule, OtherRequest, Discount, AlreadyReceived)
_REQUESTS = (*_CHANGES, AddressGiven, Reason, PrepaidAccept)


def _unread_address(obs: Observation, sig: Sig) -> bool:
    """The model saw only "[address]" and could not tell what is wanted. It is still about the delivery."""
    return obs.holds_address and isinstance(sig, Unclear)


def _after_booking(ctx: TurnContext, obs: Observation, sig: Sig) -> Decision:
    """SD-54: once a re-attempt is booked, the agent still makes a prepaid switch, confirmed first. Every
    other request goes to ops. The conversation stays CLOSED with ``rescued_reattempt`` throughout."""
    t = _Turn(ctx)
    _heard(t, obs)
    theirs = not t.draft.by_other  # SD-66
    offered = isinstance(t.draft.proposal, PrepaidProposal)
    if offered:
        t.update(proposal=None, question=None)
    match sig:
        case Yes() if offered and theirs:
            t.write(Action.PAYMENT_MODE, {"mode": "prepaid"})
        case PrepaidAccept() if theirs and t.can_prepay() and not _prepaid_done(ctx):
            t.update(proposal=PrepaidProposal(), question=Question.CONFIRM)
            t.say("confirm_prepaid")
            t.event(TimelineType.CONFIRM_REQUESTED, kind="prepaid")
        case No() | PrepaidDecline() if offered:
            pass  # the booking stands; nothing to say
        case _ if isinstance(sig, _REQUESTS) or _unread_address(obs, sig):
            _say_it_stands(t, sig)
    return t.done()


def _prepaid_done(ctx: TurnContext) -> bool:
    return ctx.writes.applied(Action.PAYMENT_MODE) or ctx.writes.active(Action.PAYMENT_MODE)


# --------------------------------------------------------------------------------------------- flows


def _other(t: _Turn, sig: Sig) -> None:
    """DEV-011: a signal that names another allowed fix switches to it; anything else asks again."""
    match sig:
        case Schedule() if t.flow is not Flow.RESCHEDULE and t.allowed("reattempt"):
            t.switch(Flow.RESCHEDULE)
            _reschedule(t, sig, None)
        case PrepaidAccept() | Reason(reason=Why.NO_CASH) if t.flow is not Flow.PREPAID and t.can_prepay():
            t.switch(Flow.PREPAID)
            if isinstance(sig, PrepaidAccept):
                t.propose(PrepaidProposal())
            else:
                t.ask(Question.ACCEPTANCE)
        case Reason(reason=Why.ADDRESS_WRONG) if t.flow is not Flow.ADDRESS and t.allowed("address"):
            t.switch(Flow.ADDRESS)
            t.ask(Question.ADDRESS)
        case Reason(reason=Why.NOT_ORDERED):
            _not_ordered(t)
        case _:
            t.ask_again("clarify")


def _reschedule(t: _Turn, sig: Sig, obs: Observation | None) -> None:
    if not t.allowed("reattempt"):
        t.handover(HandoverReason.NO_ALLOWED_ACTION)
        return
    confirming = t.state is State.CONFIRMING and isinstance(t.draft.proposal, ReattemptProposal)
    match sig:
        case Schedule(day=day, slot=slot):
            _schedule(t, day, slot)
        case Yes() if confirming:
            _book(t)
        case No() if confirming:
            t.update(proposal=None, day=None, slot=None)
            t.ask(Question.DAY)
        case No() | PrepaidDecline() if not confirming:
            t.fallback("reattempt")
        case _:
            _other(t, sig)


def _schedule(t: _Turn, day: DayExpr | None, slot: Slot | None) -> None:
    """A day, a slot, or both; also a correction of a proposal waiting for yes."""
    proposal = t.draft.proposal
    known_day, known_slot = t.draft.day, t.draft.slot
    if isinstance(proposal, ReattemptProposal):
        known_day, known_slot = _calendar(proposal.date), proposal.slot
    new_day, new_slot = day or known_day, slot or known_slot
    t.update(proposal=None)
    if new_day is None:
        if new_slot == t.draft.slot:  # nothing new
            t.ask_again("clarify")
            return
        t.update(slot=new_slot)
        t.ask(Question.DAY)
        return
    resolved = resolve_day(new_day, new_slot, t.ctx.now)
    if isinstance(resolved, DateRejected):
        t.update(day=None, slot=None if resolved.reason == "slot_passed" else new_slot)
        if not t.count_try(Question.DAY):
            t.ask(Question.DAY, "ask_day_invalid", day_reason=resolved.reason, dates=resolved.options)
        return
    t.update(day=_calendar(resolved.date), slot=new_slot)
    if new_slot is None:
        repeated = known_day is not None and resolved.date == _date_of(t, known_day)
        if repeated and t.draft.question is Question.SLOT and t.count_try(Question.SLOT):
            return
        t.ask(Question.SLOT)
        return
    t.propose(ReattemptProposal(date=resolved.date, slot=new_slot))


def _calendar(day: date) -> CalendarDay:
    """A day already resolved is kept as a date, so that "tomorrow" does not move overnight."""
    return CalendarDay(day=day.day, month=day.month)


def _date_of(t: _Turn, expr: DayExpr) -> date | None:
    resolved = resolve_day(expr, None, t.ctx.now)
    return None if isinstance(resolved, DateRejected) else resolved.date


def _book(t: _Turn) -> None:
    """A late "yes" can fall outside the window, so the date is checked again."""
    proposal = t.draft.proposal
    checked = validate_concrete(proposal.date, proposal.slot, t.ctx.now)
    if isinstance(checked, DateRejected):
        t.update(proposal=None, day=None, slot=None)
        t.ask(Question.DAY, "ask_day_invalid", day_reason=checked.reason, dates=checked.options)
        return
    t.write(Action.REATTEMPT, {"date": proposal.date.isoformat(), "slot": proposal.slot.value})


def _address(t: _Turn, sig: Sig, obs: Observation) -> None:
    confirming = t.state is State.CONFIRMING and isinstance(t.draft.proposal, AddressProposal)
    match sig:
        case AddressGiven():
            _address_given(t, obs, confirming)
        case AddressOk() if not confirming:
            t.fallback("address")
        case Yes() if confirming:
            p = t.draft.proposal
            t.write(
                Action.ADDRESS,
                {"line1": p.line1, "landmark": p.landmark, "city": p.city, "pincode": p.pincode},
            )
        case No() if confirming:
            t.update(proposal=None)
            t.ask(Question.ADDRESS)
        case _:
            _other(t, sig)


def _address_given(t: _Turn, obs: Observation, confirming: bool) -> None:
    parse = obs.address
    if parse is None:
        raise NoTransition("an address signal without a parsed address")
    if confirming and not parse.added and parse.pincode_format in ("ok", "none"):
        t.ask_again("clarify")
        return
    draft = parse.draft
    t.update(address=draft, proposal=None)

    def drop_pincode() -> None:
        t.update(address=draft.model_copy(update={"pincode": None, "pincode_status": "unchecked"}))

    def pincode_problem(key: str, **values: Any) -> None:
        drop_pincode()
        if not t.count_try(Question.PINCODE):
            t.ask(Question.PINCODE, key, **values)

    if parse.pincode_format not in ("ok", "none"):
        pincode_problem("bad_pincode", pincode_reason=parse.pincode_format)
        return
    match obs.pincode:
        case BadFormat(reason=reason):
            pincode_problem("bad_pincode", pincode_reason=reason)
            return
        case NotServiceable():
            pincode_problem("pincode_not_serviceable")
            return
        case CheckUnavailable():
            drop_pincode()
            t.ask(Question.PINCODE, "pincode_check_retry")
            return
        case None:
            pass
        case _:  # serviceable
            draft = draft.model_copy(update={"pincode_status": "serviceable"})
            t.update(address=draft)
    missing = tuple(f for f in ("line1", "landmark", "pincode") if not getattr(draft, f))
    if missing or draft.pincode_status != "serviceable":
        missing = missing or ("pincode",)
        if not parse.added and t.count_try(Question.ADDRESS):
            return
        question = Question.PINCODE if missing == ("pincode",) else Question.ADDRESS
        t.ask(question, "ask_address_missing", missing=missing)
        return
    t.propose(
        AddressProposal(
            line1=draft.line1,
            landmark=draft.landmark,
            city=draft.city or t.ctx.ndr.city,  # the customer's city only if they named one (T20)
            pincode=draft.pincode,
        )
    )


def _prepaid(t: _Turn, sig: Sig, obs: Observation) -> None:
    if not t.can_prepay():
        t.fallback("prepaid")
        return
    confirming = t.state is State.CONFIRMING and isinstance(t.draft.proposal, PrepaidProposal)
    match sig:
        case Yes() | PrepaidAccept():
            if confirming:
                t.write(Action.PAYMENT_MODE, {"mode": "prepaid"})
            else:
                t.propose(PrepaidProposal())
        case No() | PrepaidDecline():
            day, slot = _said_when(obs)
            if (day or slot) and t.allowed("reattempt"):  # "no, cash only: come on Wednesday"
                t.declined = tuple(dict.fromkeys((*t.declined, "prepaid")))
                t.switch(Flow.RESCHEDULE)
                _schedule(t, day, slot)
            else:
                t.fallback("prepaid")
        case _:
            _other(t, sig)


def _refusal(t: _Turn, sig: Sig, obs: Observation) -> None:
    match sig:
        case Reason(reason=Why.NOT_ORDERED):
            _not_ordered(t)
        case Schedule() if t.allowed("reattempt"):
            t.switch(Flow.RESCHEDULE)
            _reschedule(t, sig, obs)
        case Reason(reason=Why.NOT_HOME) if t.allowed("reattempt"):
            t.switch(Flow.RESCHEDULE)
            day, slot = _said_when(obs)
            if day or slot:
                _schedule(t, day, slot)
            else:
                t.ask(Question.DAY)
        case Reason(reason=Why.ADDRESS_WRONG) if t.allowed("address"):
            t.switch(Flow.ADDRESS)
            t.ask(Question.ADDRESS)
        case Reason(reason=Why.NO_CASH) if t.can_prepay():
            t.switch(Flow.PREPAID)
            t.ask(Question.ACCEPTANCE)
        case Reason(reason=Why.NO_CASH) if t.allowed("reattempt"):
            t.switch(Flow.RESCHEDULE)
            t.ask(Question.DAY)
        case Reason():
            _ask_options(t)
        case PrepaidAccept() if t.can_prepay():
            t.switch(Flow.PREPAID)
            t.propose(PrepaidProposal())
        case _:
            t.ask_again("clarify")


def _general(t: _Turn, sig: Sig, obs: Observation) -> None:
    """SD-59: the reason is unknown, so what the customer wants picks the flow. Nothing is confirmed or
    written here."""
    asked_order = t.current_question() is Question.ORDER
    day, slot = _said_when(obs)
    if isinstance(sig, Yes) and asked_order and (day or slot):  # "yes, come tomorrow evening"
        sig = Schedule(day, slot)
    match sig:
        case Yes() if asked_order:
            _ask_options(t)
        case No() if asked_order:
            t.ask(Question.WHAT_WRONG)
        case Schedule() | Redeliver() if not t.allowed("reattempt"):
            t.handover(HandoverReason.NO_ALLOWED_ACTION)
        case Redeliver():
            t.switch(Flow.RESCHEDULE)
            t.ask(Question.DAY)
        case _:
            _refusal(t, sig, obs)


def _cancel(t: _Turn, sig: Sig, obs: Observation) -> None:
    proposal = t.draft.proposal
    confirming = t.state is State.CONFIRMING and isinstance(proposal, CancelProposal)
    match sig:
        case Yes() if confirming:
            t.write(Action.RTO, {"reason": RTO_REASON[proposal.cause]})
        case No() if confirming:
            t.fallback("cancel")
        case _:
            _other(t, sig)


_FLOWS = {
    Flow.RESCHEDULE: _reschedule,
    Flow.ADDRESS: _address,
    Flow.PREPAID: _prepaid,
    Flow.REFUSAL: _refusal,
    Flow.CANCEL: _cancel,
    Flow.GENERAL: _general,
}


# --------------------------------------------------------------------------------------- the ledger


def decide_refused(ctx: TurnContext, reason: RefusalReason, action: Action | None = None) -> Decision:
    """The ledger would not take the write (LLD 05 §4)."""
    t = _Turn(ctx)
    t.update(proposal=None)
    match reason:
        case "ALREADY_BOOKED":
            t.say("booking_stands")
            t.needs_ops(HandoverReason.CHANGE_REQUEST.value)
            t.close(Outcome.RESCUED_REATTEMPT)
        case "AFTER_RTO":
            if action is Action.REATTEMPT:  # SD-53: the customer asked for a delivery
                t.say("rto_override")
            t.close(Outcome.RTO)
        case _:
            t.handover(HandoverReason.WRITE_UNRESOLVED)
    return t.done()


# -------------------------------------------------------------------------------------- after a write

_SUCCESS = {
    Action.ADDRESS: "address_updated",
    Action.PAYMENT_MODE: "prepaid_switched",
    Action.RTO: "rto_confirmed",
}


def decide_after_write(ctx: TurnContext, results: Sequence[SettledWrite], *, live: bool) -> Decision:
    """LLD 05 §3.9. Desk writes change the state but queue no agent reply.

    A desk write that fails leaves a conversation alone unless it was waiting for that write.
    """
    t = _Turn(ctx)
    for settled in results:
        _after(t, settled, live)
    d = t.done()
    if any(s.source == "human" for s in results):
        d = replace(d, replies=())
    return d


def _after(t: _Turn, settled: SettledWrite, live: bool) -> None:
    action, result = settled.action, settled.result
    waiting = t.state is State.WRITING
    human = settled.source == "human"
    if action is Action.PAYMENT_MODE and t.ctx.conv.outcome is Outcome.RESCUED_REATTEMPT:
        _prepaid_after_booking(t, result, human, live)
        return
    match result:
        case Confirmed() | Reconciled():
            if action is Action.OPT_OUT:
                return
            if action is Action.REATTEMPT:
                t.say(
                    "booking_confirmed",
                    date=date.fromisoformat(settled.payload["date"]),
                    slot=Slot(settled.payload["slot"]),
                )
            else:
                t.say(_SUCCESS[action])
            t.update(proposal=None)
            t.close(OUTCOME[action])
            if action is Action.REATTEMPT and not human:
                _offer_wanted_prepaid(t)
        case Rejected(code="OPTED_OUT"):
            t.suppress = True
            t.needs_ops("tms_opted_out")
            t.close(Outcome.OPTED_OUT, reason="tms_opted_out")
        case Pending():
            if live:
                t.set(state=State.WRITING)
                t.say("write_pending_notice")
            else:  # no background retry for an eval conversation
                t.say("write_pending_notice")
                if not human:
                    t.handover(HandoverReason.WRITE_UNRESOLVED)
                    t.parts.pop()  # the pending notice is the only message
                    t.kind = "reply"
                else:
                    t.needs_ops(HandoverReason.WRITE_UNRESOLVED.value)
        case _ if human and not waiting:
            return
        case Rejected(code="BAD_DATE" | "BAD_SLOT") if not human:
            t.switch(Flow.RESCHEDULE)
            t.alerts.append(AlertKind.TMS_VALIDATION_MISMATCH)
            if not t.count_try(Question.DAY):
                t.ask(Question.DAY, "ask_day_invalid", day_reason="tms", dates=valid_dates(t.ctx.now))
        case Rejected(code="BAD_PINCODE" | "NOT_SERVICEABLE") if not human:
            address = t.draft.address.model_copy(update={"pincode": None, "pincode_status": "unchecked"})
            t.update(address=address, proposal=None)
            if not t.count_try(Question.PINCODE):
                t.ask(Question.PINCODE, "pincode_not_serviceable")
        case Rejected(code="AFTER_RTO") if action is Action.REATTEMPT and not human:
            t.say("rto_override")  # SD-53: an RTO from the TMS side overrode the booking
            t.update(proposal=None)
            t.close(Outcome.RTO)
        case Rejected() | Failed():
            t.handover(HandoverReason.WRITE_UNRESOLVED)
        case _:
            raise NoTransition(f"no rule for a write result of {action}")


def _offer_wanted_prepaid(t: _Turn) -> None:
    """SD-70: the second fix of the same message, with its own yes (SD-54)."""
    if not t.draft.wants_prepaid or not t.can_prepay() or _prepaid_done(t.ctx):
        return
    t.update(proposal=PrepaidProposal(), question=Question.CONFIRM, wants_prepaid=False)
    t.say("confirm_prepaid")
    t.event(TimelineType.CONFIRM_REQUESTED, kind="prepaid")


def _prepaid_after_booking(t: _Turn, result: WriteResult, human: bool, live: bool) -> None:
    """SD-54: the outcome stays ``rescued_reattempt``; a switch that does not go through goes to ops."""
    match result:
        case Confirmed() | Reconciled():
            t.say("prepaid_switched")
            t.set(state=State.CLOSED)
        case Pending() if live:
            t.set(state=State.WRITING)
            t.say("write_pending_notice")
        case Rejected(code="OPTED_OUT"):
            t.suppress = True
            t.needs_ops("tms_opted_out")
            t.set(state=State.CLOSED)
        case _ if human and t.state is not State.WRITING:
            return
        case _:
            t.needs_ops(HandoverReason.WRITE_UNRESOLVED.value)
            t.set(state=State.CLOSED)
            t.say("handover_notice")


__all__ = [
    "REOPENABLE",
    "NoTransition",
    "can_reopen",
    "classify",
    "decide",
    "decide_after_write",
    "decide_refused",
    "left_with_ops",
    "map_clock",
    "no_reply_decision",
    "not_fixable_decision",
    "reminder_decision",
    "stop_decision",
]
