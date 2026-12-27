"""The conversation rules as tables: no database, no model (LLD 05 §6)."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from app.conversation.decide import (
    can_reopen,
    classify,
    decide,
    decide_after_write,
    decide_refused,
    left_with_ops,
    map_clock,
    not_fixable_decision,
    reminder_decision,
)
from app.conversation.flows import FIRST_QUESTION, initial_flow, opener_key, opener_language
from app.conversation.types import (
    MAX_TRIES,
    OFF_TOPIC,
    AddressGiven,
    CancelProposal,
    ContactFacts,
    Decision,
    Draft,
    NdrFacts,
    Observation,
    PrepaidProposal,
    Question,
    ReattemptProposal,
    Redeliver,
    SettledWrite,
    TurnContext,
    Unclear,
    WritesSummary,
)
from app.core.enums import (
    Action,
    ChannelName,
    Flow,
    HandoverReason,
    Language,
    Mode,
    Outcome,
    ReasonCode,
    Slot,
    State,
    TimelineType,
    WriteStatus,
)
from app.core.records import ConversationRow, Sealed, WriteRow
from app.core.writes import Confirmed, Failed, Pending, Reconciled, Rejected
from app.domain.address import AddressDraft, AddressProposal, parse_address
from app.domain.brands import BrandConfig
from app.domain.dates import CalendarDay, RelativeDay
from app.domain.pincode import BadFormat, CheckUnavailable, NotServiceable, Serviceable
from app.understanding import rules
from app.understanding.schema import Also, Intent, RefusalReason, Schedule, Understanding

NOW = datetime(2026, 12, 24, 6, 0, tzinfo=UTC)  # Thursday, 11:30 IST
ALL_FIXES = ("reattempt", "address", "prepaid")


def context(
    flow: Flow = Flow.RESCHEDULE,
    state: State = State.COLLECTING,
    *,
    draft: Draft | None = None,
    reason: ReasonCode | None = ReasonCode.CUSTOMER_NOT_REACHABLE,
    allowed: tuple[str, ...] = ALL_FIXES,
    payment_mode: str = "COD",
    opted_out: bool = False,
    writes: dict | None = None,
    **conv,
) -> TurnContext:
    """The general flow only runs while the reason is unknown, so there ``reason`` is always None."""
    reason = None if flow is Flow.GENERAL else reason
    row = (
        dict(
            id="C1",
            tenant_ref="t",
            ndr_id="N1",
            channel=ChannelName("eval"),
            flow=flow,
            state=state,
            mode=Mode.AGENT,
            assigned_to=None,
            language=Language.EN,
            version=1,
            lease_owner=None,
            lease_token=0,
            lease_until=None,
            draft=None,
            tries={},
            declined=(),
            stop_plan=None,
            outcome=None,
            outcome_reason=None,
            needs_ops=False,
            needs_ops_reason=None,
            abuse_flag=False,
            reminder_sent_at=None,
            opened_at=NOW,
            first_contact_at=NOW,
            last_inbound_at=None,
            last_message_at=NOW,
            resolved_at=None,
            created_at=NOW,
            updated_at=NOW,
        )
        | conv
    )
    return TurnContext(
        conv=ConversationRow(**row),
        ndr=NdrFacts("t", "N1", "AWB1", "Plum", reason, None, payment_mode, "Pune", "Kurta"),
        contact=ContactFacts("K1", opted_out),
        brand=BrandConfig(
            brand="Plum",
            tone="neutral",
            languages=(Language.EN,),
            allowed_actions=frozenset(allowed),
            ops_contact="+91-00000-00000 (demo)",
        ),
        draft=draft or Draft(question=FIRST_QUESTION[flow]),
        writes=WritesSummary(writes or {}),
        now=NOW,
    )


def llm(
    intent: Intent, *, day=None, slot=None, clock=None, reason=None, confidence=0.9, **extra
) -> Observation:
    schedule = Schedule(day=day, slot=slot, clock_time=clock) if day or slot or clock else None
    return Observation(
        now=NOW,
        language=Language.EN,
        rule=rules.NeedsLLM(),
        understanding=Understanding(
            language=Language.EN,
            intent=intent,
            schedule=schedule,
            refusal_reason=reason,
            confidence=confidence,
            **extra,
        ),
    )


def ruled(rule) -> Observation:
    return Observation(now=NOW, language=Language.EN, rule=rule)


def address(text: str, previous: AddressDraft | None = None, pincode=None) -> Observation:
    parse = parse_address(text, previous or AddressDraft())
    return Observation(
        now=NOW, language=Language.EN, rule=rules.AddressText(), address=parse, pincode=pincode
    )


def keys(decision) -> list[str]:
    return [part.key for reply in decision.replies for part in reply.parts]


def changed(decision, name: str):
    return getattr(decision.changes, name) if name in decision.changes.model_fields_set else None


PARSO = RelativeDay(offset_days=2)
TOMORROW = RelativeDay(offset_days=1)
REATTEMPT = ReattemptProposal(date=date(2026, 12, 26), slot=Slot.MORNING)
NEW_ADDRESS = AddressProposal(line1="2 Lane", landmark="City Mall", city="Pune", pincode="411045")
PROPOSALS = {
    Flow.RESCHEDULE: REATTEMPT,
    Flow.ADDRESS: NEW_ADDRESS,
    Flow.PREPAID: PrepaidProposal(),
    Flow.REFUSAL: None,
    Flow.CANCEL: CancelProposal(cause="customer_cancel"),
    Flow.GENERAL: None,
}
GENERAL_QUESTIONS = (Question.ORDER, Question.WHAT_WRONG, Question.WHOSE, Question.OPTIONS)


def handed_over(reason: HandoverReason, **kwargs) -> TurnContext:
    return context(
        state=State.HANDED_OVER,
        outcome=Outcome.HANDED_OVER,
        outcome_reason=reason.value,
        needs_ops=True,
        needs_ops_reason=reason.value,
        **kwargs,
    )


def after(ctx: TurnContext, decision) -> TurnContext:
    """The context of the next message, once the decision has been stored."""
    changes = {name: getattr(decision.changes, name) for name in decision.changes.model_fields_set}
    return replace(ctx, conv=ctx.conv.model_copy(update=changes), draft=decision.draft or ctx.draft)


def confirming(flow: Flow, **kwargs) -> TurnContext:
    return context(
        flow, State.CONFIRMING, draft=Draft(question=Question.CONFIRM, proposal=PROPOSALS[flow]), **kwargs
    )


# ------------------------------------------------------------------------------------------ coverage

OBSERVATIONS = {
    "stop": ruled(rules.Stop()),
    "abuse": ruled(rules.Abuse("abuse.en")),
    "callback": ruled(rules.CallbackRequest()),
    "cancel": llm(Intent.CANCEL_ORDER),
    "not_ordered": llm(Intent.NOT_ORDERED),
    "discount": llm(Intent.DISCOUNT_OR_REFUND),
    "discount_with_day": llm(Intent.DISCOUNT_OR_REFUND, day=TOMORROW),
    "change": llm(Intent.CHANGE_BOOKING),
    "off_topic": llm(Intent.OFF_TOPIC),
    "non_text": Observation(now=NOW, language=Language.EN, non_text=True),
    "unclear": llm(Intent.UNCLEAR),
    "gateway_failed": Observation(now=NOW, language=Language.EN, rule=rules.NeedsLLM(), gateway_failed=True),
    "yes": ruled(rules.Yes()),
    "no": ruled(rules.No()),
    "schedule": llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING),
    "slot_only": llm(Intent.SCHEDULE, slot=Slot.EVENING),
    "redeliver": llm(Intent.SCHEDULE),
    "wrong_number": llm(Intent.WRONG_NUMBER),
    "ask_why": llm(Intent.ASK_WHY),
    "ask_why_with_day": llm(Intent.ASK_WHY, day=TOMORROW),
    "other_request": llm(Intent.OTHER_REQUEST),
    "bereaved": llm(Intent.BEREAVEMENT),
    "already_received": llm(Intent.ALREADY_RECEIVED),
    "language_request": llm(Intent.LANGUAGE_REQUEST, wanted_language=Language.HI),
    "yes_with_day": llm(Intent.CONFIRM_YES, day=TOMORROW, slot=Slot.EVENING),
    "address_text": address("flat 2, Green Lane, near City Mall, 411045", pincode=Serviceable("411045")),
    "address_ok": ruled(rules.AddressOk()),
    "accept_prepaid": llm(Intent.ACCEPT_PREPAID),
    "decline_prepaid": llm(Intent.DECLINE_PREPAID),
    **{f"reason_{r.value}": llm(Intent.GIVE_REASON, reason=r) for r in RefusalReason},
}


FLOW_QUESTIONS = [(flow, FIRST_QUESTION[flow]) for flow in Flow if flow is not Flow.GENERAL] + [
    (Flow.GENERAL, question) for question in GENERAL_QUESTIONS
]


@pytest.mark.parametrize("name", OBSERVATIONS)
@pytest.mark.parametrize("state", list(State))
@pytest.mark.parametrize(("flow", "question"), FLOW_QUESTIONS)
@pytest.mark.parametrize("reason", [ReasonCode.CUSTOMER_NOT_REACHABLE, None])
def test_every_flow_state_and_signal_has_a_rule(reason, flow, question, state, name) -> None:
    proposal = PROPOSALS[flow] if state is State.CONFIRMING else None
    draft = Draft(question=Question.CONFIRM if proposal else question, proposal=proposal)
    decision = decide(context(flow, state, draft=draft, reason=reason), OBSERVATIONS[name])
    if decision.writes:  # RTO and every other write only after an explicit yes
        assert name in ("yes", "yes_with_day") or (flow is Flow.PREPAID and name == "accept_prepaid")
        assert state is State.CONFIRMING
    if name == "stop":
        assert not decision.writes
    if flow is Flow.GENERAL:  # nothing is written from there, and a proposal belongs to a fix
        assert not decision.writes
        assert decision.draft is None or not decision.draft.proposal or changed(decision, "flow")


# SD-63, SD-76
SILENT = {"off_topic", "unclear", "gateway_failed", "non_text", "yes", "no", "discount", "language_request"}


@pytest.mark.parametrize("name", OBSERVATIONS)
@pytest.mark.parametrize("outcome", list(Outcome))
@pytest.mark.parametrize(("flow", "question"), FLOW_QUESTIONS)
def test_every_message_to_a_closed_conversation_has_a_rule(flow, question, outcome, name) -> None:
    ctx = context(flow, State.CLOSED, draft=Draft(question=question), outcome=outcome, resolved_at=NOW)
    decision = decide(ctx, OBSERVATIONS[name])
    assert not decision.writes
    state = changed(decision, "state")
    if name == "stop":
        assert state is (None if outcome is Outcome.OPTED_OUT else State.STOPPING)
    elif outcome in (Outcome.OFF_TOPIC_CLOSED, Outcome.ABUSE_CLOSED) and name not in SILENT | {"abuse"}:
        assert state in (State.COLLECTING, State.CONFIRMING, State.HANDED_OVER) and decision.replies
    else:
        assert state is None


@pytest.mark.parametrize("name", OBSERVATIONS)
@pytest.mark.parametrize("reason", list(HandoverReason))
@pytest.mark.parametrize(("flow", "question"), FLOW_QUESTIONS)
def test_every_message_after_a_handover_has_a_rule(flow, question, reason, name) -> None:
    ctx = handed_over(reason, flow=flow, draft=Draft(question=question))
    decision = decide(ctx, OBSERVATIONS[name])
    if reason in (HandoverReason.NOT_FIXABLE, HandoverReason.WRONG_NUMBER) and name != "stop":  # SD-63
        assert not decision.replies and changed(decision, "state") is None
        assert decision.changes.model_fields_set == ({"abuse_flag"} if name == "abuse" else set())
        assert [e.type for e in decision.timeline] == ["ABUSE_FLAGGED"] * (name == "abuse")
    else:
        assert decision.replies


# ---------------------------------------------------------------------------------------- precedence


@pytest.mark.parametrize(
    ("rule", "intent", "expected"),
    [
        (rules.Stop(), Intent.ABUSE, "Stop"),
        (rules.Abuse("abuse.en"), Intent.CANCEL_ORDER, "Abuse"),
        (rules.CallbackRequest(), Intent.STOP, "CallbackRequest"),
        (rules.NeedsLLM(), Intent.STOP, "Stop"),
        (rules.NeedsLLM(), Intent.CALLBACK_REQUEST, "CallbackRequest"),
        (rules.NeedsLLM(), Intent.WRONG_NUMBER, "WrongNumber"),
        (rules.NeedsLLM(), Intent.ASK_WHY, "AskWhy"),
        (rules.NeedsLLM(), Intent.OTHER_REQUEST, "OtherRequest"),
        (rules.NeedsLLM(), Intent.SCHEDULE, "Redeliver"),  # no day and no slot
        (rules.Yes(), Intent.WRONG_NUMBER, "Yes"),
    ],
)
def test_rules_come_before_the_model(rule, intent, expected) -> None:
    obs = Observation(now=NOW, language=Language.EN, rule=rule, understanding=llm(intent).understanding)
    assert type(classify(obs)).__name__ == expected


def test_low_confidence_is_unclear() -> None:
    assert isinstance(classify(llm(Intent.CANCEL_ORDER, confidence=0.4)), Unclear)
    assert isinstance(classify(llm(Intent.WRONG_NUMBER, confidence=0.4)), Unclear)
    assert isinstance(classify(address("flat 2, Green Lane")), AddressGiven)


@pytest.mark.parametrize(
    ("clock", "slot"),
    [("09:00", Slot.MORNING), ("12:00", Slot.AFTERNOON), ("15:59", Slot.AFTERNOON), ("16:00", Slot.EVENING)],
)
def test_clock_times_map_to_slots(clock, slot) -> None:
    assert map_clock(clock) is slot


# ---------------------------------------------------------------------------------------- reschedule


def test_day_and_slot_are_confirmed_before_the_write() -> None:
    decision = decide(context(state=State.OPENED), llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING))
    assert keys(decision) == ["confirm_reattempt"]
    assert decision.draft.proposal == REATTEMPT
    assert changed(decision, "state") is State.CONFIRMING
    assert not decision.writes


def test_yes_writes_the_proposal() -> None:
    decision = decide(confirming(Flow.RESCHEDULE), ruled(rules.Yes()))
    assert [(w.action, w.payload) for w in decision.writes] == [
        (Action.REATTEMPT, {"date": "2026-12-26", "slot": "morning"})
    ]
    assert changed(decision, "state") is State.WRITING


def test_a_late_yes_for_a_past_date_asks_again() -> None:
    draft = Draft(
        question=Question.CONFIRM, proposal=ReattemptProposal(date=date(2026, 12, 23), slot=Slot.EVENING)
    )
    decision = decide(context(state=State.CONFIRMING, draft=draft), ruled(rules.Yes()))
    assert keys(decision) == ["ask_day_invalid"] and not decision.writes


def test_a_slot_completes_the_stored_day() -> None:
    first = decide(context(), llm(Intent.SCHEDULE, day=PARSO))
    assert keys(first) == ["ask_slot"]
    assert first.draft.day == CalendarDay(day=26, month=12)
    second = decide(context(draft=first.draft), llm(Intent.SCHEDULE, slot=Slot.MORNING))
    assert second.draft.proposal == REATTEMPT


def test_a_correction_while_confirming_keeps_the_other_half() -> None:
    decision = decide(confirming(Flow.RESCHEDULE), llm(Intent.SCHEDULE, slot=Slot.EVENING))
    assert decision.draft.proposal == ReattemptProposal(date=date(2026, 12, 26), slot=Slot.EVENING)


def test_a_date_outside_the_window_counts_a_try() -> None:
    decision = decide(context(), llm(Intent.SCHEDULE, day=RelativeDay(offset_days=9), slot=Slot.MORNING))
    assert keys(decision) == ["ask_day_invalid"]
    assert changed(decision, "tries") == {"day": 1}


@pytest.mark.parametrize(
    "intent", [Intent.UNCLEAR, Intent.SCHEDULE, Intent.ASK_WHY, Intent.DISCOUNT_OR_REFUND]
)
def test_the_third_try_hands_over(intent) -> None:
    decision = decide(context(tries={"day": 2}), llm(intent))
    assert changed(decision, "state") is State.HANDED_OVER
    assert changed(decision, "outcome_reason") == "tries_exhausted"
    assert changed(decision, "needs_ops") is True
    assert keys(decision)[-1] == "handover_notice"


def test_a_discount_is_declined_and_the_question_repeated() -> None:
    assert keys(decide(context(), llm(Intent.DISCOUNT_OR_REFUND))) == ["decline_discount", "ask_day"]
    with_day = decide(context(), llm(Intent.DISCOUNT_OR_REFUND, day=TOMORROW, slot=Slot.EVENING))
    assert keys(with_day) == ["decline_discount", "confirm_reattempt"]


@pytest.mark.parametrize(
    ("flow", "question", "allowed", "options"),
    [
        (Flow.PREPAID, Question.ACCEPTANCE, ALL_FIXES, ("reattempt", "prepaid", "cancel")),
        (Flow.REFUSAL, Question.REASON, ("reattempt",), ("reattempt", "cancel")),
        (Flow.PREPAID, Question.ACCEPTANCE, ("prepaid",), ("prepaid", "cancel")),
    ],
)
def test_a_discount_ask_is_answered_with_a_re_attempt_or_return_offer(
    flow, question, allowed, options
) -> None:
    ctx = context(flow, draft=Draft(question=question), allowed=allowed)
    decision = decide(ctx, llm(Intent.DISCOUNT_OR_REFUND))
    assert keys(decision) == ["decline_discount", "refusal_options"]
    assert decision.replies[0].parts[1].values["options"] == options
    assert not decision.writes


def test_non_text_costs_no_try() -> None:
    photo = decide(context(), OBSERVATIONS["non_text"])
    assert keys(photo) == ["ask_text_only", "ask_day"]
    assert changed(photo, "tries") is None


# ------------------------------------------------------------------------------------------- fallbacks


def test_declining_every_fix_ends_at_cancel_then_the_desk() -> None:
    prepaid = context(Flow.PREPAID, reason=ReasonCode.COD_NOT_READY)
    offered = decide(prepaid, llm(Intent.DECLINE_PREPAID))
    assert keys(offered) == ["offer_reattempt"]
    assert changed(offered, "flow") is Flow.RESCHEDULE
    assert changed(offered, "declined") == ("prepaid",)

    cancel = decide(context(declined=("prepaid",)), ruled(rules.No()))
    assert keys(cancel) == ["confirm_cancel"] and not cancel.writes
    assert changed(cancel, "flow") is Flow.CANCEL

    refused = confirming(Flow.CANCEL, declined=("prepaid", "reattempt"))
    end = decide(refused, ruled(rules.No()))
    assert changed(end, "outcome_reason") == "no_allowed_action"


def test_a_brand_without_the_fix_hands_over() -> None:
    decision = decide(context(allowed=()), llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING))
    assert changed(decision, "outcome_reason") == "no_allowed_action"


# ------------------------------------------------------------------------------------ cancel, refusal


@pytest.mark.parametrize(
    ("observation", "cause"),
    [
        (llm(Intent.NOT_ORDERED), "not_ordered"),
        (llm(Intent.CANCEL_ORDER), "customer_cancel"),
        (llm(Intent.GIVE_REASON, reason=RefusalReason.NOT_ORDERED), "not_ordered"),
    ],
)
def test_a_cancel_is_confirmed_first(observation, cause) -> None:
    decision = decide(context(Flow.REFUSAL), observation)
    assert keys(decision) == ["confirm_cancel"] and not decision.writes
    assert decision.draft.proposal == CancelProposal(cause=cause)


def test_yes_to_a_cancel_returns_the_order_and_saying_cancel_again_does_not() -> None:
    yes = decide(confirming(Flow.CANCEL), ruled(rules.Yes()))
    assert [w.action for w in yes.writes] == [Action.RTO]
    again = decide(confirming(Flow.CANCEL), llm(Intent.CANCEL_ORDER))
    assert keys(again) == ["confirm_cancel"] and not again.writes
    assert changed(again, "tries") == {"confirm": 1}


def test_changed_mind_lists_the_fixes_with_cancel_last() -> None:
    decision = decide(context(Flow.REFUSAL), llm(Intent.GIVE_REASON, reason=RefusalReason.CHANGED_MIND))
    assert keys(decision) == ["refusal_options"]
    assert decision.replies[0].parts[0].values["options"] == ("reattempt", "address", "prepaid", "cancel")
    assert decision.draft.question is Question.OPTIONS


# ---------------------------------------------------------------------------------------------- address


def test_a_short_pincode_is_asked_again_then_confirmed() -> None:
    ctx = context(Flow.ADDRESS, reason=ReasonCode.ADDRESS_ISSUE)
    first = decide(ctx, address("flat 2, Green Lane, near City Mall, pincode 41102"))
    assert keys(first) == ["bad_pincode"]
    assert changed(first, "tries") == {"pincode": 1}

    draft = first.draft
    second = decide(
        context(Flow.ADDRESS, draft=draft),
        address("sorry, 411021 hai", draft.address, pincode=Serviceable("411021")),
    )
    assert keys(second) == ["confirm_address"]
    assert second.draft.proposal.pincode == "411021"
    assert second.draft.proposal.city == "Pune"


@pytest.mark.parametrize(
    ("pincode", "key", "tries"),
    [
        (NotServiceable("999999"), "pincode_not_serviceable", {"pincode": 1}),
        (BadFormat("unknown"), "bad_pincode", {"pincode": 1}),
        (CheckUnavailable(), "pincode_check_retry", None),
    ],
)
def test_a_pincode_that_cannot_be_used_is_dropped(pincode, key, tries) -> None:
    obs = address("flat 2, Green Lane, near City Mall, 999999", pincode=pincode)
    decision = decide(context(Flow.ADDRESS), obs)
    assert keys(decision) == [key]
    assert changed(decision, "tries") == tries
    assert decision.draft.address.pincode is None


def test_the_missing_parts_are_asked_for() -> None:
    decision = decide(context(Flow.ADDRESS), address("flat 2, Green Lane"))
    assert keys(decision) == ["ask_address_missing"]
    assert decision.replies[0].parts[0].values["missing"] == ("landmark", "pincode")


def test_address_is_correct_offers_a_reattempt() -> None:
    decision = decide(context(Flow.ADDRESS, reason=ReasonCode.ADDRESS_ISSUE), ruled(rules.AddressOk()))
    assert keys(decision) == ["offer_reattempt"]


def test_yes_writes_the_new_address() -> None:
    decision = decide(confirming(Flow.ADDRESS), ruled(rules.Yes()))
    assert decision.writes[0].payload == {
        "line1": "2 Lane",
        "landmark": "City Mall",
        "city": "Pune",
        "pincode": "411045",
    }


# ------------------------------------------------------------------------------------------ interrupts


@pytest.mark.parametrize(
    "state", [State.OPENED, State.CONFIRMING, State.WRITING, State.HANDED_OVER, State.CLOSED]
)
def test_stop_opts_out_and_writes_nothing_else(state) -> None:
    outcome = Outcome.RESCUED_REATTEMPT if state is State.CLOSED else None
    decision = decide(context(state=state, outcome=outcome, opted_out=True), ruled(rules.Stop()))
    assert keys(decision) == ["stop_confirm"]
    assert decision.replies[0].kind == "stop_confirm"
    assert changed(decision, "state") is State.STOPPING
    assert decision.changes.stop_plan.steps_done == []
    assert decision.suppress_contact and not decision.writes


@pytest.mark.parametrize(
    "ctx", [context(state=State.STOPPING), context(state=State.CLOSED, outcome=Outcome.OPTED_OUT)]
)
def test_a_second_stop_does_nothing(ctx) -> None:
    decision = decide(ctx, ruled(rules.Stop()))
    assert not decision.replies and not decision.changes.model_fields_set


def test_abuse_closes_politely_without_a_write() -> None:
    decision = decide(context(), ruled(rules.Abuse("abuse.en")))
    assert keys(decision) == ["abuse_close"] and not decision.writes
    assert changed(decision, "outcome") is Outcome.ABUSE_CLOSED
    assert changed(decision, "abuse_flag") is True


def test_abuse_after_a_booking_keeps_the_outcome() -> None:
    decision = decide(
        context(state=State.CLOSED, outcome=Outcome.RESCUED_REATTEMPT), ruled(rules.Abuse("abuse.en"))
    )
    assert changed(decision, "outcome") is None and changed(decision, "abuse_flag") is True


def test_call_me_goes_to_the_desk_and_is_not_an_opt_out() -> None:
    decision = decide(context(), ruled(rules.CallbackRequest()))
    assert changed(decision, "outcome_reason") == "callback_request"
    assert keys(decision) == ["handover_notice"]
    assert not decision.suppress_contact and not decision.writes


def test_a_change_request_after_a_booking_leaves_it_standing() -> None:
    ctx = context(state=State.CLOSED, outcome=Outcome.RESCUED_REATTEMPT)
    decision = decide(ctx, llm(Intent.SCHEDULE, day=TOMORROW))
    assert keys(decision) == ["booking_stands"]
    assert changed(decision, "needs_ops_reason") == "change_request"
    assert changed(decision, "outcome") is None
    assert not decide(ctx, llm(Intent.UNCLEAR)).replies


# SD-54: after a booked re-attempt only a prepaid switch is still the agent's; everything else is ops'.


def booked(**kwargs) -> TurnContext:
    return context(state=State.CLOSED, outcome=Outcome.RESCUED_REATTEMPT, **kwargs)


OFFERED = Draft(question=Question.CONFIRM, proposal=PrepaidProposal())


def test_prepaid_after_a_booking_is_confirmed_first() -> None:
    decision = decide(booked(), llm(Intent.ACCEPT_PREPAID))
    assert keys(decision) == ["confirm_prepaid"] and not decision.writes
    assert isinstance(decision.draft.proposal, PrepaidProposal)
    assert changed(decision, "state") is None and changed(decision, "outcome") is None


def test_yes_to_prepaid_after_a_booking_writes_it() -> None:
    decision = decide(booked(draft=OFFERED), ruled(rules.Yes()))
    assert [w.action for w in decision.writes] == [Action.PAYMENT_MODE]
    assert changed(decision, "state") is State.WRITING and changed(decision, "outcome") is None
    assert decision.draft.proposal is None


def test_no_to_prepaid_after_a_booking_leaves_the_booking_alone() -> None:
    decision = decide(booked(draft=OFFERED), ruled(rules.No()))
    assert not decision.replies and not decision.writes and decision.draft.proposal is None


@pytest.mark.parametrize(
    "obs",
    [
        ruled(rules.Cancel()),
        ruled(rules.AddressText()),
        llm(Intent.CHANGE_BOOKING),
        llm(Intent.GIVE_REASON, reason=RefusalReason.ADDRESS_WRONG),
    ],
)
def test_any_other_request_after_a_booking_goes_to_ops(obs) -> None:
    decision = decide(booked(), obs)
    assert keys(decision) == ["booking_stands"] and not decision.writes
    assert changed(decision, "needs_ops_reason") == "change_request"
    assert changed(decision, "outcome") is None


@pytest.mark.parametrize("ctx", [booked(payment_mode="PREPAID"), booked(allowed=("reattempt",))])
def test_prepaid_that_cannot_be_done_after_a_booking_goes_to_ops(ctx) -> None:
    assert keys(decide(ctx, llm(Intent.ACCEPT_PREPAID))) == ["booking_stands"]


@pytest.mark.parametrize("result", [Confirmed(), Reconciled()])
def test_a_prepaid_switch_after_a_booking_keeps_the_reattempt_outcome(result) -> None:
    ctx = writing(outcome=Outcome.RESCUED_REATTEMPT)
    decision = decide_after_write(ctx, [settled(result, Action.PAYMENT_MODE)], live=True)
    assert keys(decision) == ["prepaid_switched"]
    assert changed(decision, "state") is State.CLOSED and changed(decision, "outcome") is None


@pytest.mark.parametrize("result", [Rejected("UNKNOWN"), Failed(), Pending(None)])
def test_a_prepaid_switch_after_a_booking_that_fails_goes_to_ops(result) -> None:
    ctx = writing(outcome=Outcome.RESCUED_REATTEMPT)
    decision = decide_after_write(ctx, [settled(result, Action.PAYMENT_MODE)], live=False)
    assert keys(decision) == ["handover_notice"]
    assert changed(decision, "state") is State.CLOSED and changed(decision, "outcome") is None
    assert changed(decision, "needs_ops_reason") == "write_unresolved"


def test_a_late_reply_after_a_handover_resumes() -> None:
    ctx = context(
        state=State.HANDED_OVER,
        outcome=Outcome.HANDED_OVER,
        outcome_reason="no_reply",
        needs_ops=True,
        tries={"day": 2},
    )
    decision = decide(ctx, llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING))
    assert keys(decision) == ["confirm_reattempt"]
    assert changed(decision, "state") is State.CONFIRMING
    assert changed(decision, "needs_ops") is False and changed(decision, "tries") == {}
    assert decision.changes.outcome is None and "outcome" in decision.changes.model_fields_set
    assert TimelineType.CONVERSATION_RESUMED in [e.type for e in decision.timeline]


def test_an_unresolved_write_is_not_resumed_while_in_flight() -> None:
    row = WriteRow(
        id="W1",
        conversation_id="C1",
        tenant_ref="t",
        ndr_id="N1",
        awb="AWB1",
        action=Action.REATTEMPT,
        payload=Sealed(blob=b"x"),
        payload_hash="h",
        idempotency_key="k",
        key_ref="eval",
        source="agent",
        status=WriteStatus.PENDING,
        reject_code=None,
        replayed=False,
        attempts=1,
        first_attempt_at=NOW,
        last_attempt_at=NOW,
        next_retry_at=None,
        retry_round=0,
        settled_at=None,
        created_at=NOW,
    )
    ctx = context(state=State.HANDED_OVER, outcome_reason="write_unresolved", writes={Action.REATTEMPT: row})
    assert keys(decide(ctx, llm(Intent.UNCLEAR))) == ["write_pending_notice"]


# ---------------------------------------------------------------------------- the general flow (SD-59)


def asked(question: Question, **kwargs) -> TurnContext:
    return context(Flow.GENERAL, draft=Draft(question=question), **kwargs)


REASONS = {r: llm(Intent.GIVE_REASON, reason=r) for r in RefusalReason}
CONFIRM_BOOKING = (Flow.RESCHEDULE, Question.CONFIRM, ["confirm_reattempt"])


@pytest.mark.parametrize(
    ("question", "obs", "flow", "next_question", "said"),
    [
        (Question.ORDER, ruled(rules.Yes()), Flow.GENERAL, Question.OPTIONS, ["refusal_options"]),
        (Question.ORDER, llm(Intent.CONFIRM_YES), Flow.GENERAL, Question.OPTIONS, ["refusal_options"]),
        (Question.ORDER, ruled(rules.No()), Flow.GENERAL, Question.WHAT_WRONG, ["ask_what_wrong"]),
        (Question.WHOSE, llm(Intent.NOT_ORDERED), Flow.CANCEL, Question.CONFIRM, ["confirm_cancel"]),
        (Question.WHOSE, REASONS[RefusalReason.NOT_ORDERED], Flow.CANCEL, Question.CONFIRM,
         ["confirm_cancel"]),
        (Question.WHOSE, llm(Intent.CANCEL_ORDER), Flow.GENERAL, Question.WHOSE, ["clarify", "ask_whose"]),
        # everything the customer wants can be said at once
        (Question.ORDER, llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING), *CONFIRM_BOOKING),
        (Question.ORDER, llm(Intent.CONFIRM_YES, day=PARSO, slot=Slot.MORNING), *CONFIRM_BOOKING),
        *(
            (question, obs, *expected)
            for question in GENERAL_QUESTIONS
            for obs, expected in [
                (llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING), CONFIRM_BOOKING),
                (llm(Intent.SCHEDULE, day=PARSO), (Flow.RESCHEDULE, Question.SLOT, ["ask_slot"])),
                (llm(Intent.SCHEDULE), (Flow.RESCHEDULE, Question.DAY, ["ask_day"])),
                (llm(Intent.ACCEPT_PREPAID), (Flow.PREPAID, Question.CONFIRM, ["confirm_prepaid"])),
                (REASONS[RefusalReason.ADDRESS_WRONG], (Flow.ADDRESS, Question.ADDRESS, ["ask_address"])),
                (REASONS[RefusalReason.NO_CASH], (Flow.PREPAID, Question.ACCEPTANCE, ["offer_prepaid"])),
                (REASONS[RefusalReason.NOT_HOME], (Flow.RESCHEDULE, Question.DAY, ["ask_day"])),
                (REASONS[RefusalReason.OTHER], (Flow.GENERAL, Question.OPTIONS, ["refusal_options"])),
                (REASONS[RefusalReason.CHANGED_MIND], (Flow.GENERAL, Question.OPTIONS, ["refusal_options"])),
                (llm(Intent.ASK_WHY),
                 (Flow.RESCHEDULE, Question.DAY, ["no_clear_reason", "offer_reattempt"])),
            ]
        ),
        *(
            (question, obs, *expected)
            for question in (Question.ORDER, Question.WHAT_WRONG, Question.OPTIONS)
            for obs, expected in [
                (llm(Intent.NOT_ORDERED), (Flow.GENERAL, Question.WHOSE, ["ask_whose"])),
                (REASONS[RefusalReason.NOT_ORDERED], (Flow.GENERAL, Question.WHOSE, ["ask_whose"])),
                (llm(Intent.CANCEL_ORDER), (Flow.CANCEL, Question.CONFIRM, ["confirm_cancel"])),
                (llm(Intent.DISCOUNT_OR_REFUND),
                 (Flow.GENERAL, Question.OPTIONS, ["decline_discount", "refusal_options"])),
            ]
        ),
    ],
)  # fmt: skip
def test_the_general_flow_goes_where_the_customer_wants(question, obs, flow, next_question, said) -> None:
    ctx = asked(question, state=State.OPENED)
    decision = decide(ctx, obs)
    then = after(ctx, decision)
    assert (then.conv.flow, then.draft.question) == (flow, next_question)
    assert keys(decision) == said
    assert not decision.writes


@pytest.mark.parametrize(
    ("question", "again"),
    [
        (Question.ORDER, "ask_order"),
        (Question.WHAT_WRONG, "ask_what_wrong"),
        (Question.WHOSE, "ask_whose"),
        (Question.OPTIONS, "refusal_options"),
    ],
)
def test_an_answer_that_does_not_help_is_asked_again_then_goes_to_ops(question, again) -> None:
    ctx = asked(question)
    for n in range(1, MAX_TRIES):
        decision = decide(ctx, llm(Intent.UNCLEAR))
        assert keys(decision) == ["clarify", again]
        ctx = after(ctx, decision)
        assert ctx.conv.tries == {question.value: n}
    assert changed(decide(ctx, llm(Intent.UNCLEAR)), "outcome_reason") == "tries_exhausted"


@pytest.mark.parametrize("name", ["yes", "no"])
@pytest.mark.parametrize("question", [Question.WHAT_WRONG, Question.WHOSE, Question.OPTIONS])
def test_yes_and_no_answer_only_the_question_about_the_order(question, name) -> None:
    assert changed(decide(asked(question), OBSERVATIONS[name]), "tries") == {question.value: 1}


@pytest.mark.parametrize("flow", list(Flow))
@pytest.mark.parametrize("reason", [ReasonCode.CUSTOMER_NOT_REACHABLE, None])
@pytest.mark.parametrize(
    "name", sorted(set(OBSERVATIONS) - {"non_text", "stop", "schedule", "slot_only", "address_text"})
)
def test_the_same_message_again_and_again_always_ends(name, reason, flow) -> None:
    """Each repeat moves the conversation on or costs a try. (A photo costs none, and a day that was
    given is only confirmed again.)"""
    ctx = context(flow, reason=reason)
    for _ in range(12):
        if ctx.conv.state not in (State.COLLECTING, State.CONFIRMING):
            return
        ctx = after(ctx, decide(ctx, OBSERVATIONS[name]))
    pytest.fail(f"still {ctx.conv.state} at {ctx.draft.question}")


@pytest.mark.parametrize(
    ("allowed", "payment_mode", "options"),
    [
        (ALL_FIXES, "COD", ("reattempt", "address", "prepaid", "cancel")),
        (ALL_FIXES, "PREPAID", ("reattempt", "address", "cancel")),
        (("address",), "COD", ("address", "cancel")),
    ],
)
def test_the_options_are_what_the_order_and_the_brand_allow(allowed, payment_mode, options) -> None:
    ctx = asked(Question.ORDER, allowed=allowed, payment_mode=payment_mode)
    decision = decide(ctx, ruled(rules.Yes()))
    assert decision.replies[0].parts[0].values["options"] == options


@pytest.mark.parametrize("question", GENERAL_QUESTIONS)
@pytest.mark.parametrize("name", OBSERVATIONS)
def test_a_prepaid_order_is_never_offered_online_payment(name, question) -> None:
    ctx = asked(question, payment_mode="PREPAID")
    for _ in range(3):  # the same message, then declining what is offered
        if ctx.conv.state in (State.CLOSED, State.STOPPING, State.HANDED_OVER):
            return
        decision = decide(ctx, OBSERVATIONS[name])
        assert not {"offer_prepaid", "confirm_prepaid"} & set(keys(decision))
        for part in (part for reply in decision.replies for part in reply.parts):
            assert "prepaid" not in part.values.get("options", ())
        ctx = after(ctx, decision)
        declined = decide(ctx, ruled(rules.No()))
        assert not {"offer_prepaid", "confirm_prepaid"} & set(keys(declined))


@pytest.mark.parametrize(
    ("allowed", "payment_mode", "obs"),
    [
        ((), "COD", ruled(rules.Yes())),  # nothing left to offer but a cancellation
        (("prepaid",), "PREPAID", ruled(rules.Yes())),
        (("address", "prepaid"), "COD", llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING)),
        (("address", "prepaid"), "COD", llm(Intent.SCHEDULE)),
        ((), "COD", llm(Intent.ASK_WHY)),
    ],
)
def test_a_general_request_the_brand_does_not_allow_goes_to_ops(allowed, payment_mode, obs) -> None:
    ctx = asked(Question.ORDER, allowed=allowed, payment_mode=payment_mode)
    decision = decide(ctx, obs)
    assert changed(decision, "outcome_reason") == "no_allowed_action"
    assert keys(decision)[-1] == "handover_notice"


def test_no_cash_without_a_prepaid_switch_asks_for_a_day() -> None:
    for ctx in (asked(Question.ORDER, payment_mode="PREPAID"), asked(Question.ORDER, allowed=("reattempt",))):
        decision = decide(ctx, REASONS[RefusalReason.NO_CASH])
        assert keys(decision) == ["ask_day"] and changed(decision, "flow") is Flow.RESCHEDULE


def test_with_an_unknown_reason_the_address_is_one_of_the_fallbacks() -> None:
    ctx = context(Flow.RESCHEDULE, reason=None)
    offers = []
    no = ruled(rules.No())
    for answer in (no, llm(Intent.DECLINE_PREPAID), ruled(rules.AddressOk()), no):
        decision = decide(ctx, answer)
        offers += keys(decision)
        ctx = after(ctx, decision)
    assert offers == ["offer_prepaid", "offer_address", "confirm_cancel", "handover_notice"]


def test_never_ordered_after_leaving_the_general_flow_still_asks_whose_order_it_is() -> None:
    """The opener may have reached a stranger, who must not cancel the order (SD-62)."""
    why = decide(asked(Question.ORDER), llm(Intent.ASK_WHY))
    ctx = after(asked(Question.ORDER), why)
    decision = decide(ctx, llm(Intent.NOT_ORDERED))
    assert keys(decision) == ["ask_whose"]
    ctx = after(ctx, decision)
    decision = decide(ctx, llm(Intent.NOT_ORDERED))
    assert keys(decision) == ["confirm_cancel"]
    assert decision.draft.proposal == CancelProposal(cause="not_ordered")
    known = decide(context(Flow.RESCHEDULE), llm(Intent.NOT_ORDERED))
    assert keys(known) == ["confirm_cancel"]  # SD-04, as for every known reason


# ------------------------------------------------------------------ wrong number, why, other requests


@pytest.mark.parametrize("state", [State.OPENED, State.REMINDED, State.COLLECTING, State.CONFIRMING])
@pytest.mark.parametrize("flow", list(Flow))
@pytest.mark.parametrize(
    ("intent", "reason", "said"),
    [
        (Intent.WRONG_NUMBER, "wrong_number", "wrong_number_notice"),
        (Intent.OTHER_REQUEST, "other_request", "handover_notice"),
    ],
)
def test_what_the_agent_cannot_do_goes_to_ops_from_every_flow(intent, reason, said, flow, state) -> None:
    ctx = confirming(flow) if state is State.CONFIRMING else context(flow, state)
    decision = decide(ctx, llm(intent))
    assert keys(decision) == [said] and not decision.writes
    assert changed(decision, "state") is State.HANDED_OVER
    assert changed(decision, "outcome_reason") == changed(decision, "needs_ops_reason") == reason


def test_we_say_so_when_we_do_not_know_why() -> None:
    offer = ["no_clear_reason", "offer_reattempt"]
    for flow in (Flow.GENERAL, Flow.PREPAID, Flow.CANCEL):
        assert keys(decide(context(flow, reason=None), llm(Intent.ASK_WHY))) == offer
    again = decide(context(Flow.RESCHEDULE, reason=None), llm(Intent.ASK_WHY))
    assert keys(again) == ["no_clear_reason", "ask_day"] and changed(again, "tries") == {"day": 1}
    kept = decide(confirming(Flow.RESCHEDULE, reason=None), llm(Intent.ASK_WHY))
    assert keys(kept) == ["no_clear_reason", "confirm_reattempt"] and kept.draft is None
    with_day = decide(asked(Question.ORDER), llm(Intent.ASK_WHY, day=PARSO, slot=Slot.MORNING))
    assert keys(with_day) == ["no_clear_reason", "confirm_reattempt"]
    known = decide(context(Flow.RESCHEDULE), llm(Intent.ASK_WHY))
    assert keys(known) == ["clarify", "ask_day"]


def test_why_with_a_brand_that_allows_no_re_attempt_lists_the_options() -> None:
    allowed = ("address", "prepaid")
    ctx = context(
        Flow.PREPAID,
        State.CONFIRMING,
        reason=None,
        allowed=allowed,
        draft=Draft(question=Question.CONFIRM, proposal=PrepaidProposal()),
    )
    decision = decide(ctx, llm(Intent.ASK_WHY))
    assert keys(decision) == ["no_clear_reason", "refusal_options"]
    then = after(ctx, decision)
    assert (then.conv.flow, then.conv.state) == (Flow.GENERAL, State.COLLECTING)
    assert then.draft.proposal is None
    again = decide(then, llm(Intent.ASK_WHY))
    assert changed(again, "tries") == {"options": 1}


def test_deliver_it_again_without_a_day_is_understood_only_in_the_general_flow() -> None:
    assert isinstance(classify(llm(Intent.SCHEDULE)), Redeliver)
    for flow, question in ((Flow.PREPAID, "offer_prepaid"), (Flow.REFUSAL, "ask_refusal_reason")):
        assert keys(decide(context(flow), llm(Intent.SCHEDULE))) == ["clarify", question]


# ------------------------------------------------------------------------------------ off-topic (SD-61)


def test_off_topic_is_steered_back_twice_then_closed() -> None:
    ctx = context(needs_ops=True, needs_ops_reason="callback_request")
    for n in (1, 2):
        decision = decide(ctx, llm(Intent.OFF_TOPIC))
        assert keys(decision) == ["steer_back", "ask_day"]
        ctx = after(ctx, decision)
        assert ctx.conv.tries == {OFF_TOPIC: n}  # no try of the question
    decision = decide(ctx, llm(Intent.OFF_TOPIC))
    assert keys(decision) == ["off_topic_close"]
    assert decision.replies[0].parts[0].values["ops_contact"] == "+91-00000-00000 (demo)"
    assert changed(decision, "state") is State.CLOSED and changed(decision, "resolved_at") == NOW
    assert changed(decision, "outcome") is Outcome.OFF_TOPIC_CLOSED
    assert changed(decision, "needs_ops") is False


@pytest.mark.parametrize("name", sorted(set(OBSERVATIONS) - {"off_topic", "stop", "abuse", "callback"}))
def test_any_other_message_starts_the_off_topic_count_again(name) -> None:
    ctx = context(tries={OFF_TOPIC: 2, "slot": 1})
    decision = decide(ctx, OBSERVATIONS[name])
    then = after(ctx, decision)
    assert OFF_TOPIC not in then.conv.tries and then.conv.tries["slot"] == 1
    if then.conv.state in (State.COLLECTING, State.CONFIRMING):
        assert keys(decide(then, llm(Intent.OFF_TOPIC)))[0] == "steer_back"


def test_off_topic_while_confirming_keeps_the_proposal_until_the_close() -> None:
    ctx = confirming(Flow.RESCHEDULE)
    for _ in range(2):
        decision = decide(ctx, llm(Intent.OFF_TOPIC))
        assert keys(decision) == ["steer_back", "confirm_reattempt"]
        ctx = after(ctx, decision)
        assert (ctx.conv.state, ctx.draft.proposal) == (State.CONFIRMING, REATTEMPT)
    assert [w.action for w in decide(ctx, ruled(rules.Yes())).writes] == [Action.REATTEMPT]
    closed = after(ctx, decide(ctx, llm(Intent.OFF_TOPIC)))
    assert closed.draft.proposal is None
    assert not decide(closed, ruled(rules.Yes())).writes


def test_off_topic_after_a_handover_starts_at_one() -> None:
    ctx = handed_over(HandoverReason.TRIES_EXHAUSTED, tries={"day": 3, OFF_TOPIC: 2})
    decision = decide(ctx, llm(Intent.OFF_TOPIC))
    assert keys(decision) == ["steer_back", "ask_day"] and changed(decision, "tries") == {OFF_TOPIC: 1}


def test_off_topic_while_a_booking_is_made_does_not_close() -> None:
    ctx = context(state=State.WRITING, tries={OFF_TOPIC: 2})
    decision = decide(ctx, llm(Intent.OFF_TOPIC))
    assert keys(decision) == ["write_pending_notice"] and not decision.changes.model_fields_set


# ------------------------------------------------------------------------------- writing again (SD-63)


def off_topic_closed(flow: Flow = Flow.RESCHEDULE, **kwargs) -> TurnContext:
    ctx = confirming(flow, **kwargs) if PROPOSALS[flow] else context(flow, **kwargs)
    ctx = replace(ctx, conv=ctx.conv.model_copy(update={"tries": {OFF_TOPIC: 2, "day": 2}}))
    return after(ctx, decide(ctx, llm(Intent.OFF_TOPIC)))


def test_a_message_about_the_delivery_reopens_an_off_topic_close() -> None:
    ctx = off_topic_closed()
    assert can_reopen(ctx)
    decision = decide(ctx, llm(Intent.SCHEDULE, day=PARSO, slot=Slot.MORNING))
    assert keys(decision) == ["confirm_reattempt"]
    then = after(ctx, decision).conv
    assert (then.state, then.outcome, then.outcome_reason, then.resolved_at) == (
        State.CONFIRMING, None, None, None,
    )  # fmt: skip
    assert then.tries == {}
    assert decision.timeline[0].type is TimelineType.CONVERSATION_RESUMED


@pytest.mark.parametrize(
    ("intent", "reason", "said"),
    [
        (Intent.CALLBACK_REQUEST, "callback_request", "handover_notice"),
        (Intent.OTHER_REQUEST, "other_request", "handover_notice"),
        (Intent.WRONG_NUMBER, "wrong_number", "wrong_number_notice"),
    ],
)
def test_after_an_off_topic_close_a_request_for_ops_is_handed_over(intent, reason, said) -> None:
    decision = decide(off_topic_closed(), llm(intent))
    assert keys(decision) == [said]
    assert changed(decision, "state") is State.HANDED_OVER and changed(decision, "needs_ops") is True
    assert changed(decision, "outcome") is Outcome.HANDED_OVER
    assert changed(decision, "outcome_reason") == reason and decision.changes.resolved_at is None
    assert "resolved_at" in decision.changes.model_fields_set


@pytest.mark.parametrize(
    ("intent", "said"),
    [
        (Intent.DISCOUNT_OR_REFUND, ["decline_discount", "confirm_reattempt"]),
        (Intent.CONFIRM_YES, ["confirm_reattempt"]),
        (Intent.CONFIRM_NO, ["confirm_reattempt"]),
        (Intent.OFF_TOPIC, []),
    ],
)
def test_a_day_in_the_message_is_about_the_delivery(intent, said) -> None:
    assert keys(decide(off_topic_closed(), llm(intent, day=PARSO, slot=Slot.MORNING))) == said
    assert keys(decide(off_topic_closed(), llm(intent))) == []


@pytest.mark.parametrize("name", OBSERVATIONS)
def test_a_conversation_that_cannot_be_reopened_stays_silent(name) -> None:
    ctx = off_topic_closed()
    if name == "stop":
        return
    for blocked in (replace(ctx, superseded=True), replace(ctx, ndr=replace(ctx.ndr, closed_in_tms=True))):
        assert not can_reopen(blocked)
        decision = decide(blocked, OBSERVATIONS[name])
        assert not decision.replies and changed(decision, "state") is None


@pytest.mark.parametrize("reason", [ReasonCode.CUSTOMER_REFUSED, None])
def test_a_cancellation_that_went_with_the_close_is_not_waiting_after_it(reason) -> None:
    ctx = off_topic_closed(Flow.CANCEL, reason=reason)
    decision = decide(ctx, llm(Intent.CHANGE_BOOKING))
    assert keys(decision) == ["clarify", "refusal_options"]
    then = after(ctx, decision)
    assert then.conv.flow is (Flow.GENERAL if reason is None else Flow.REFUSAL)
    assert (then.conv.state, then.draft.question) == (State.COLLECTING, Question.OPTIONS)


def test_stop_in_a_conversation_that_another_one_replaced_is_left_to_the_desk() -> None:
    """Only one conversation of an NDR can be active, so this one cannot run the STOP plan."""
    ctx = replace(off_topic_closed(), superseded=True)
    decision = decide(ctx, ruled(rules.Stop()))
    assert keys(decision) == ["stop_confirm"] and decision.suppress_contact
    assert changed(decision, "state") is None and changed(decision, "outcome") is Outcome.OPTED_OUT
    assert changed(decision, "needs_ops_reason") == "stop_opt_out_failed"
    assert not decide(after(ctx, decision), ruled(rules.Stop())).replies


def test_a_reason_the_customer_cannot_fix_goes_to_ops_without_a_message() -> None:
    ctx = context(state=State.NEW, reason=None, opened_at=None)
    decision = not_fixable_decision(ctx)
    assert not decision.replies and not decision.jobs and not decision.writes
    assert changed(decision, "state") is State.HANDED_OVER and changed(decision, "opened_at") is None
    assert changed(decision, "outcome_reason") == changed(decision, "needs_ops_reason") == "not_fixable"
    assert [(e.type, e.details) for e in decision.timeline] == [
        (TimelineType.HANDED_OVER, {"reason": "not_fixable"})
    ]


@pytest.mark.parametrize("reason", [HandoverReason.NOT_FIXABLE, HandoverReason.WRONG_NUMBER])
def test_a_desk_write_does_not_let_the_agent_back_in(reason) -> None:
    ctx = handed_over(reason)
    pending = decide_after_write(ctx, [settled(Pending(NOW), source="human")], live=True)
    ctx = after(ctx, pending)
    assert ctx.conv.state is State.WRITING
    assert not decide(ctx, llm(Intent.UNCLEAR)).replies
    failed = after(ctx, decide_after_write(ctx, [settled(Failed(), source="human")], live=True))
    assert failed.conv.state is State.HANDED_OVER and left_with_ops(failed.conv)
    assert failed.conv.needs_ops_reason == "write_unresolved"  # what the desk has to look at now
    booked_ = after(ctx, decide_after_write(ctx, [settled(Confirmed(), source="human")], live=True))
    assert booked_.conv.outcome is Outcome.RESCUED_REATTEMPT
    change = decide(booked_, llm(Intent.CHANGE_BOOKING))
    # the parcel is an ordinary order again, but a wrong number still belongs to a stranger
    assert keys(change) == ([] if reason is HandoverReason.WRONG_NUMBER else ["booking_stands"])


# ---------------------------------------------------------------------------------------- after a write


def settled(result, action=Action.REATTEMPT, source="agent") -> SettledWrite:
    return SettledWrite(action, result, source, {"date": "2026-12-26", "slot": "morning"})


def writing(**kwargs) -> TurnContext:
    return context(state=State.WRITING, **kwargs)


@pytest.mark.parametrize(
    ("action", "key", "outcome"),
    [
        (Action.REATTEMPT, "booking_confirmed", Outcome.RESCUED_REATTEMPT),
        (Action.ADDRESS, "address_updated", Outcome.RESCUED_ADDRESS),
        (Action.PAYMENT_MODE, "prepaid_switched", Outcome.RESCUED_PREPAID),
        (Action.RTO, "rto_confirmed", Outcome.RTO),
    ],
)
@pytest.mark.parametrize("result", [Confirmed(), Reconciled()])
def test_an_applied_write_closes_with_its_outcome(action, key, outcome, result) -> None:
    decision = decide_after_write(writing(), [settled(result, action)], live=True)
    assert keys(decision) == [key]
    assert changed(decision, "outcome") is outcome and changed(decision, "state") is State.CLOSED


def test_a_pending_write_waits_when_live_and_hands_over_in_eval() -> None:
    live = decide_after_write(writing(), [settled(Pending(NOW))], live=True)
    assert keys(live) == ["write_pending_notice"] and changed(live, "outcome") is None
    evaluation = decide_after_write(writing(), [settled(Pending(None))], live=False)
    assert keys(evaluation) == ["write_pending_notice"]
    assert changed(evaluation, "outcome_reason") == "write_unresolved"


def test_an_rto_from_the_tms_that_overrides_a_reattempt_is_told() -> None:  # SD-53
    decision = decide_after_write(writing(), [settled(Rejected("AFTER_RTO"))], live=True)
    assert keys(decision) == ["rto_override"]
    assert decision.replies[0].parts[0].values["ops_contact"] == "+91-00000-00000 (demo)"
    assert changed(decision, "outcome") is Outcome.RTO and changed(decision, "state") is State.CLOSED
    refused = decide_refused(confirming(Flow.RESCHEDULE), "AFTER_RTO", Action.REATTEMPT)
    assert keys(refused) == ["rto_override"] and changed(refused, "outcome") is Outcome.RTO


@pytest.mark.parametrize(
    ("code", "key"), [("BAD_DATE", "ask_day_invalid"), ("NOT_SERVICEABLE", "pincode_not_serviceable")]
)
def test_a_rejected_value_is_asked_for_again(code, key) -> None:
    decision = decide_after_write(writing(), [settled(Rejected(code))], live=True)
    assert keys(decision) == [key] and changed(decision, "state") is State.COLLECTING


def test_opted_out_at_the_tms_is_silent() -> None:
    decision = decide_after_write(writing(), [settled(Rejected("OPTED_OUT"))], live=True)
    assert not decision.replies and decision.suppress_contact
    assert changed(decision, "outcome") is Outcome.OPTED_OUT


@pytest.mark.parametrize("result", [Rejected("UNKNOWN"), Failed()])
def test_any_other_failure_goes_to_the_desk(result) -> None:
    decision = decide_after_write(writing(), [settled(result)], live=True)
    assert changed(decision, "outcome_reason") == "write_unresolved"


def test_a_desk_write_sends_no_agent_reply() -> None:
    done = decide_after_write(context(), [settled(Confirmed(), source="human")], live=True)
    assert changed(done, "state") is State.CLOSED and not done.replies
    failed = decide_after_write(context(), [settled(Failed(), source="human")], live=True)
    assert not failed.changes.model_fields_set and not failed.replies


@pytest.mark.parametrize(
    ("reason", "outcome"),
    [("ALREADY_BOOKED", Outcome.RESCUED_REATTEMPT), ("AFTER_RTO", Outcome.RTO), ("DUPLICATE", None)],
)
def test_a_write_the_ledger_refuses(reason, outcome) -> None:
    decision = decide_refused(confirming(Flow.RESCHEDULE), reason)
    if outcome is None:
        assert changed(decision, "outcome_reason") == "write_unresolved"
    else:
        assert changed(decision, "outcome") is outcome


# -------------------------------------------------------------------------------------- first contact


@pytest.mark.parametrize(
    ("reason", "allowed", "flow", "key"),
    [
        (ReasonCode.CUSTOMER_NOT_REACHABLE, ALL_FIXES, Flow.RESCHEDULE, "opener.CUSTOMER_NOT_REACHABLE"),
        (ReasonCode.FUTURE_DELIVERY_REQUESTED, ALL_FIXES, Flow.RESCHEDULE,
         "opener.FUTURE_DELIVERY_REQUESTED"),
        (ReasonCode.ADDRESS_ISSUE, ALL_FIXES, Flow.ADDRESS, "opener.ADDRESS_ISSUE"),
        (ReasonCode.ADDRESS_ISSUE, ("reattempt",), Flow.RESCHEDULE, "opener.reschedule"),
        (ReasonCode.COD_NOT_READY, ALL_FIXES, Flow.PREPAID, "opener.COD_NOT_READY"),
        (ReasonCode.COD_NOT_READY, ("reattempt",), Flow.RESCHEDULE, "opener.reschedule"),
        (ReasonCode.CUSTOMER_REFUSED, ALL_FIXES, Flow.REFUSAL, "opener.CUSTOMER_REFUSED"),
        (None, ALL_FIXES, Flow.GENERAL, "opener.general"),
        (None, (), Flow.GENERAL, "opener.general"),
    ],
)  # fmt: skip
def test_initial_flow_and_opener(reason, allowed, flow, key) -> None:
    chosen, draft = initial_flow(reason, None, context(allowed=allowed).brand)
    assert (chosen, draft.question) == (flow, FIRST_QUESTION[flow])
    assert opener_key(chosen, reason) == key


def test_the_courier_remark_gives_the_refusal_hint() -> None:
    brand = context().brand
    remarks = {"Customer says not ordered": "not_ordered", "Refused at door": "refused_at_door"}
    for remark, hint in remarks.items():
        assert initial_flow(ReasonCode.CUSTOMER_REFUSED, remark, brand)[1].refusal_hint == hint


@pytest.mark.parametrize(
    ("preferred", "brand_languages", "expected"),
    [
        ("hi", tuple(Language), Language.HI),
        ("ta", tuple(Language), Language.TA),
        (None, tuple(Language), Language.EN),
        ("ta", (Language.HI, Language.EN), Language.HI),
        (" Hindi ", tuple(Language), Language.HI),
        ("hi-Latn", tuple(Language), Language.HINGLISH),
        ("hinglish", (Language.EN, Language.TA), Language.EN),
        ("python", tuple(Language), Language.EN),
        ("", (Language.TA,), Language.TA),
    ],
)
def test_opener_language(preferred, brand_languages, expected) -> None:
    assert opener_language(preferred, brand_languages) is expected


# ------------------------------------------------------------------------------- no write on a doubt


@pytest.mark.parametrize("day", [TOMORROW, PARSO])
def test_a_day_read_as_a_yes_is_not_booked_without_a_word_for_yes(day):
    obs = replace(llm(Intent.CONFIRM_YES, day=day, slot=Slot.MORNING), yes_word=False)
    decision = decide(confirming(Flow.RESCHEDULE), obs)
    assert not decision.writes and keys(decision) == ["confirm_reattempt"]


def test_an_address_read_as_a_yes_is_not_booked():
    obs = replace(llm(Intent.CONFIRM_YES), yes_word=False, holds_address=True)
    decision = decide(confirming(Flow.RESCHEDULE), obs)
    assert not decision.writes and keys(decision) == ["clarify", "confirm_reattempt"]


def test_a_yes_with_a_word_for_yes_is_booked():
    obs = llm(Intent.CONFIRM_YES, day=TOMORROW)
    assert [w.action for w in decide(confirming(Flow.RESCHEDULE), obs).writes] == [Action.REATTEMPT]


def test_the_day_is_kept_when_online_payment_is_declined():
    obs = llm(Intent.DECLINE_PREPAID, day=TOMORROW, slot=Slot.MORNING)
    decision = decide(context(Flow.PREPAID), obs)
    assert keys(decision) == ["confirm_reattempt"] and changed(decision, "declined") == ("prepaid",)


@pytest.mark.parametrize(
    "obs",
    [
        llm(Intent.OTHER_REQUEST),
        llm(Intent.DISCOUNT_OR_REFUND),
        replace(llm(Intent.UNCLEAR), holds_address=True),
    ],
)
@pytest.mark.parametrize("outcome", [Outcome.RESCUED_REATTEMPT, Outcome.RESCUED_PREPAID])
def test_a_request_after_a_rescue_reaches_ops(obs, outcome):
    decision = decide(context(state=State.CLOSED, outcome=outcome), obs)
    assert keys(decision) == ["booking_stands"] and changed(decision, "needs_ops")


# ----- SD-66 to SD-78 ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("intent", "extra"),
    [
        (Intent.CANCEL_ORDER, {}),
        (Intent.ACCEPT_PREPAID, {}),
        (Intent.GIVE_REASON, {"reason": RefusalReason.ADDRESS_WRONG}),
    ],
)
def test_somebody_else_cannot_change_cancel_or_prepay(intent, extra) -> None:
    decision = decide(context(), llm(intent, by_other=True, **extra))
    assert not decision.writes and changed(decision, "outcome_reason") == "other_request"
    assert decision.draft.by_other


def test_somebody_else_may_book_a_day_and_stays_somebody_else() -> None:
    first = decide(context(), llm(Intent.SCHEDULE, day=TOMORROW, slot=Slot.EVENING, by_other=True))
    assert keys(first) == ["confirm_reattempt"] and first.draft.by_other
    later = decide(context(state=State.CONFIRMING, draft=first.draft), llm(Intent.CANCEL_ORDER))
    assert changed(later, "outcome_reason") == "other_request"


def test_a_death_gets_one_message_goes_to_ops_and_the_agent_says_no_more() -> None:
    first = decide(context(), llm(Intent.BEREAVEMENT))
    assert keys(first) == ["condolence"] and not first.writes
    assert changed(first, "state") is State.HANDED_OVER and first.draft.deceased
    ctx = handed_over(HandoverReason.OTHER_REQUEST, draft=first.draft)
    assert decide(ctx, llm(Intent.CANCEL_ORDER)) == Decision()


def test_a_day_with_online_payment_books_the_day_first() -> None:
    obs = llm(Intent.SCHEDULE, day=TOMORROW, slot=Slot.EVENING, also=Also.PREPAID)
    decision = decide(context(), obs)
    assert keys(decision) == ["confirm_reattempt"] and decision.draft.wants_prepaid


def test_a_day_with_a_new_address_asks_for_the_address() -> None:
    obs = llm(Intent.GIVE_REASON, day=TOMORROW, reason=RefusalReason.ADDRESS_WRONG, also=Also.NEW_ADDRESS)
    decision = decide(context(), obs)
    assert keys(decision) == ["day_not_chosen", "ask_address"] and changed(decision, "flow") is Flow.ADDRESS


def test_a_day_for_two_parcels_books_this_one_and_says_so() -> None:
    obs = llm(Intent.SCHEDULE, day=TOMORROW, slot=Slot.EVENING, also=Also.OTHER_PARCEL)
    assert keys(decide(context(), obs)) == ["other_parcel_notice", "confirm_reattempt"]


def test_a_parcel_that_has_come_goes_to_ops_and_drops_the_proposal() -> None:
    ctx = context(
        state=State.CONFIRMING, draft=Draft(proposal=ReattemptProposal(date=NOW.date(), slot="evening"))
    )
    decision = decide(ctx, llm(Intent.ALREADY_RECEIVED))
    assert keys(decision) == ["received_notice"] and not decision.writes and decision.draft.proposal is None


def test_a_language_request_asks_again_without_counting_a_try() -> None:
    decision = decide(context(), llm(Intent.LANGUAGE_REQUEST, wanted_language=Language.TA))
    assert keys(decision) == ["ask_day"] and changed(decision, "tries") is None
    other = decide(context(), llm(Intent.LANGUAGE_REQUEST))
    assert keys(other) == ["handover_notice"]


def test_an_apology_with_a_day_reopens_a_chat_closed_for_abuse() -> None:
    ctx = context(state=State.CLOSED, outcome=Outcome.ABUSE_CLOSED, resolved_at=NOW)
    decision = decide(ctx, llm(Intent.SCHEDULE, day=TOMORROW, slot=Slot.EVENING))
    assert keys(decision) == ["confirm_reattempt"] and changed(decision, "outcome") is None


def test_the_reminder_repeats_the_open_question() -> None:
    proposal = ReattemptProposal(date=NOW.date(), slot="evening")
    ctx = context(state=State.CONFIRMING, draft=Draft(proposal=proposal))
    decision = reminder_decision(ctx)
    assert keys(decision) == ["reminder", "confirm_reattempt"]
    assert changed(decision, "state") is State.CONFIRMING and changed(decision, "reminder_sent_at") == ctx.now
