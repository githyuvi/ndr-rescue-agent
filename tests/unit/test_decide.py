"""The conversation rules as tables: no database, no model (LLD 05 §6)."""

from datetime import UTC, date, datetime

import pytest

from app.conversation.decide import classify, decide, decide_after_write, decide_refused, map_clock
from app.conversation.flows import FIRST_QUESTION, initial_flow, opener_key, opener_language
from app.conversation.types import (
    AddressGiven,
    CancelProposal,
    ContactFacts,
    Draft,
    NdrFacts,
    Observation,
    PrepaidProposal,
    Question,
    ReattemptProposal,
    SettledWrite,
    TurnContext,
    Unclear,
    WritesSummary,
)
from app.core.enums import (
    Action,
    ChannelName,
    Flow,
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
from app.understanding.schema import Intent, RefusalReason, Schedule, Understanding

NOW = datetime(2026, 12, 24, 6, 0, tzinfo=UTC)  # Thursday, 11:30 IST
ALL_FIXES = ("reattempt", "address", "prepaid")


def context(
    flow: Flow = Flow.RESCHEDULE,
    state: State = State.COLLECTING,
    *,
    draft: Draft | None = None,
    reason: ReasonCode = ReasonCode.CUSTOMER_NOT_REACHABLE,
    allowed: tuple[str, ...] = ALL_FIXES,
    payment_mode: str = "COD",
    opted_out: bool = False,
    writes: dict | None = None,
    **conv,
) -> TurnContext:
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


def llm(intent: Intent, *, day=None, slot=None, clock=None, reason=None, confidence=0.9) -> Observation:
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
}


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
    "address_text": address("flat 2, Green Lane, near City Mall, 411045", pincode=Serviceable("411045")),
    "address_ok": ruled(rules.AddressOk()),
    "accept_prepaid": llm(Intent.ACCEPT_PREPAID),
    "decline_prepaid": llm(Intent.DECLINE_PREPAID),
    **{f"reason_{r.value}": llm(Intent.GIVE_REASON, reason=r) for r in RefusalReason},
}


@pytest.mark.parametrize("name", OBSERVATIONS)
@pytest.mark.parametrize("state", list(State))
@pytest.mark.parametrize("flow", list(Flow))
def test_every_flow_state_and_signal_has_a_rule(flow: Flow, state: State, name: str) -> None:
    proposal = PROPOSALS[flow] if state is State.CONFIRMING else None
    question = Question.CONFIRM if proposal else FIRST_QUESTION[flow]
    ctx = context(flow, state, draft=Draft(question=question, proposal=proposal))
    decision = decide(ctx, OBSERVATIONS[name])
    if decision.writes:  # RTO and every other write only after an explicit yes
        assert name == "yes" or (flow is Flow.PREPAID and name == "accept_prepaid")
        assert state is State.CONFIRMING
    if name == "stop":
        assert not decision.writes


# ---------------------------------------------------------------------------------------- precedence


@pytest.mark.parametrize(
    ("rule", "intent", "expected"),
    [
        (rules.Stop(), Intent.ABUSE, "Stop"),
        (rules.Abuse("abuse.en"), Intent.CANCEL_ORDER, "Abuse"),
        (rules.CallbackRequest(), Intent.STOP, "CallbackRequest"),
        (rules.NeedsLLM(), Intent.STOP, "Stop"),
        (rules.NeedsLLM(), Intent.CALLBACK_REQUEST, "CallbackRequest"),
    ],
)
def test_rules_come_before_the_model(rule, intent, expected) -> None:
    obs = Observation(now=NOW, language=Language.EN, rule=rule, understanding=llm(intent).understanding)
    assert type(classify(obs)).__name__ == expected


def test_low_confidence_is_unclear() -> None:
    assert isinstance(classify(llm(Intent.CANCEL_ORDER, confidence=0.4)), Unclear)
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


@pytest.mark.parametrize("intent", [Intent.UNCLEAR, Intent.OFF_TOPIC, Intent.DISCOUNT_OR_REFUND])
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


def test_off_topic_is_steered_back_and_non_text_costs_no_try() -> None:
    assert keys(decide(context(), llm(Intent.OFF_TOPIC))) == ["steer_back", "ask_day"]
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
    ],
)
def test_opener_language(preferred, brand_languages, expected) -> None:
    assert opener_language(preferred, brand_languages) is expected
