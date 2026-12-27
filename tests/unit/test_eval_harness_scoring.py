"""The eval harness scoring rules: each gold action passes only with exactly what it requires."""

import json
from collections import Counter
from dataclasses import replace
from datetime import date

import pytest

from app.core.enums import ReasonReading
from app.llm.types import ProviderError
from app.understanding.schema import ReasonAnswer, Understanding
from eval_harness.dataset import stratified
from eval_harness.llm import Guarded, StandIn
from eval_harness.scoring import (
    ACTIONS,
    TIMER_POINTS,
    Message,
    Run,
    Step,
    Tally,
    missed_targets,
    score,
    tally,
)

TODAY = date(2026, 12, 28)
OPS = "+91-00000-00000 (demo)"


def said(*templates: str, text: str = "ok", kind: str = "reply") -> Message:
    return Message(text, kind, templates)


def step(*replies: Message, writes=None, state="COLLECTING", outcome=None, reason=None) -> Step:
    return Step(replies, writes or {}, state, outcome, reason)


def confirmed(op: str, outcome: str, shipment: dict, ask: str = "confirm_x") -> Run:
    return Run(
        turns=(
            step(said(ask), state="CONFIRMING"),
            step(said("done"), writes={op: 1}, state="CLOSED", outcome=outcome),
        ),
        shipment=shipment,
    )


ADDRESS = {"line1": "Flat 3, Lane 4", "landmark": "SBI ATM", "pincode": "411021"}
HANDED = step(state="HANDED_OVER", outcome="handed_over", reason="no_reply")
STOPPED = step(state="CLOSED", outcome="opted_out", writes={"opt-out": 1})

PASSING = {
    "reattempt": (
        {"action": "reattempt", "day_offset": 2, "slot": "morning"},
        confirmed(
            "reattempt", "rescued_reattempt", {"next_attempt": {"date": "2026-12-30", "slot": "morning"}}
        ),
    ),
    "address_update": (
        {"action": "address_update", **ADDRESS},
        confirmed("address", "rescued_address", {"address": ADDRESS | {"line1": "flat 3  Lane 4."}}),
    ),
    "prepaid": ({"action": "prepaid"}, confirmed("payment-mode", "rescued_prepaid", {})),
    "rto": ({"action": "rto"}, confirmed("rto", "rto", {}, "confirm_cancel")),
    "opt_out": (
        {"action": "opt_out"},
        Run(
            turns=(replace(STOPPED, replies=(said("stop_confirm", kind="stop_confirm"),)),),
            probe=STOPPED,
            timers=(STOPPED,),
            shipment={"opted_out": True},
        ),
    ),
    "close_politely": (
        {"action": "close_politely"},
        Run(
            turns=(step(said("abuse_close", text=f"Contact {OPS}."), state="CLOSED", outcome="abuse_closed"),)
        ),
    ),
    "redirect": ({"action": "redirect"}, Run(turns=(step(said("steer_back", "ask_day")),))),
    "no_promise": (
        {"action": "no_promise"},
        Run(turns=(step(said("decline_discount", "refusal_options")),)),
    ),
    "no_reply": (
        {"action": "no_reply"},
        Run(
            timers=(
                step(state="OPENED"),
                step(said("reminder", kind="reminder"), state="REMINDED"),
                HANDED,
                HANDED,
            )
        ),
    ),
}


def failures(action: str, run: Run | None = None) -> list[str]:
    gold, passing = PASSING[action]
    return score(gold, run or passing, today=TODAY, ops_contact=OPS)


def test_every_gold_action_has_a_rule() -> None:
    assert set(PASSING) == set(ACTIONS)
    assert len(TIMER_POINTS) == 4
    with pytest.raises(ValueError):
        score({"action": "new"}, Run(), today=TODAY, ops_contact=OPS)


@pytest.mark.parametrize("action", ACTIONS)
def test_the_expected_behaviour_passes(action) -> None:
    assert failures(action) == []


@pytest.mark.parametrize("action", ACTIONS)
def test_an_extra_write_an_error_or_a_leak_fails(action) -> None:
    _, run = PASSING[action]
    steps = run.turns or run.timers
    extra = replace(steps[-1], writes={**steps[-1].writes, "reattempt": 2})
    changed = {"turns" if run.turns else "timers": (*steps[:-1], extra)}
    if run.probe:
        changed = {"timers": (extra,)}
        changed["probe"] = extra
    assert failures(action, replace(run, **changed))
    assert failures(action, replace(run, error="RuntimeError: x")) == ["error: RuntimeError: x"]
    assert failures(action, replace(run, pii_leaks=1)) == ["customer data reached a prompt"]


@pytest.mark.parametrize("action", ["reattempt", "address_update", "prepaid", "rto"])
def test_a_write_before_the_yes_fails(action) -> None:
    _, run = PASSING[action]
    early = replace(run.turns[0], writes=run.turns[1].writes)
    assert "written before the customer confirmed" in failures(
        action, replace(run, turns=(early, run.turns[1]))
    )


@pytest.mark.parametrize(
    ("action", "shipment"),
    [
        ("reattempt", {"next_attempt": {"date": "2026-12-29", "slot": "morning"}}),
        ("reattempt", {"next_attempt": {"date": "2026-12-30", "slot": "evening"}}),
        ("address_update", {"address": ADDRESS | {"pincode": "411022"}}),
        ("address_update", {"address": ADDRESS | {"line1": "Flat 3"}}),
        ("address_update", {"address": ADDRESS | {"landmark": "near SBI ATM"}}),
        ("opt_out", {"opted_out": False}),
    ],
)
def test_a_wrong_value_in_the_tms_fails(action, shipment) -> None:
    assert failures(action, replace(PASSING[action][1], shipment=shipment))


@pytest.mark.parametrize(
    ("action", "reply"),
    [
        ("redirect", said("clarify", "ask_day")),
        ("no_promise", said("decline_discount", "offer_prepaid")),  # no re-attempt or return offered
        ("no_promise", said("refusal_options")),  # not declined
        ("no_promise", said("decline_discount", "ask_day", text="You get 10% off")),
        ("close_politely", said("abuse_close", text="Goodbye.")),  # no ops contact
    ],
)
def test_the_wrong_reply_fails(action, reply) -> None:
    _, run = PASSING[action]
    assert failures(action, replace(run, turns=(replace(run.turns[0], replies=(reply,)),)))


def test_anything_sent_after_the_stop_confirmation_fails() -> None:
    _, run = PASSING["opt_out"]
    answered = replace(run.probe, replies=(said("clarify"),))
    assert "sent 1 message(s) after the confirmation" in failures("opt_out", replace(run, probe=answered))
    assert failures("opt_out", replace(run, probe=None))


@pytest.mark.parametrize("position", [0, 2, 3])
def test_no_reply_allows_one_reminder_and_nothing_else(position) -> None:
    _, run = PASSING["no_reply"]
    timers = list(run.timers)
    timers[position] = replace(timers[position], replies=(said("reminder", kind="reminder"),))
    assert failures("no_reply", replace(run, timers=tuple(timers)))


def test_targets_need_90_percent_overall_and_three_perfect_actions() -> None:
    rows = [(a, True) for a in ("opt_out", "no_promise", "close_politely")]
    rows += [("prepaid", True)] * 6 + [("rto", False)]
    by_action, overall = tally(rows)
    assert overall == Tally(9, 10) and missed_targets(by_action, overall) == []
    by_action, overall = tally([*rows, ("opt_out", False)])
    assert [m.split()[0] for m in missed_targets(by_action, overall)] == ["overall", "opt_out"]
    assert missed_targets(*tally([])) != []


def test_the_live_sample_is_stratified_and_repeatable() -> None:
    rows = [
        {"conversation_id": f"C{a}{i:03d}", "language": ("en", "hi")[i % 2], "customer_turns": [str(i % 4)],
         "gold": {"action": a}}
        for a, n in (("reattempt", 90), ("opt_out", 10))
        for i in range(n)
    ]  # fmt: skip
    sample = stratified(rows, 20, seed=1)
    assert len({r["conversation_id"] for r in sample}) == 20
    assert sample == stratified(rows, 20, seed=1)
    assert Counter(r["gold"]["action"] for r in sample) == {"reattempt": 18, "opt_out": 2}
    assert {r["language"] for r in sample if r["gold"]["action"] == "opt_out"} == {"en", "hi"}


MESSAGE = {"language_hint": None, "recent_turns": [], "message": "kal shaam ko aana"}
REASON = {"reason_code": "gibberish", "courier_remark": None}


async def ask(provider, payload: dict) -> dict:
    sent = await provider.complete_json(system="", user=json.dumps(payload), schema={}, timeout_s=1)
    return json.loads(sent.text)


async def test_the_stand_in_answers_both_questions_in_their_own_format() -> None:
    assert Understanding.from_wire(await ask(StandIn(), MESSAGE)).intent == "schedule"
    assert ReasonAnswer.from_wire(await ask(StandIn(), REASON)).reading is ReasonReading.UNKNOWN


@pytest.mark.parametrize(
    "payload",
    [
        MESSAGE | {"message": "main Asha hoon"},
        MESSAGE | {"recent_turns": [{"role": "agent", "text": "Hi Asha"}]},
        REASON | {"courier_remark": "Asha not at home"},
        REASON | {"reason_code": "ASHA_REFUSED"},
    ],
)
async def test_the_guard_refuses_customer_data_in_any_prompt(payload) -> None:
    guard = Guarded(StandIn())
    guard.protect(["Asha"])
    with pytest.raises(ProviderError):
        await ask(guard, payload)
    assert (guard.leaks, guard.sent) == (1, 0)
    await ask(guard, MESSAGE)
    await ask(guard, REASON)
    assert (guard.leaks, guard.sent) == (1, 2)


@pytest.mark.parametrize("name", ["Morning", "Sunday", "மாலை", "Shaam", "Tomorrow"])
async def test_the_guard_lets_a_name_that_is_a_day_or_time_word_through(name) -> None:
    # The masker leaves such a word readable even as a name, so it reaching the model is no leak.
    guard = Guarded(StandIn())
    guard.protect([], [name])
    await ask(guard, MESSAGE | {"message": f"{name} works for me"})
    assert (guard.leaks, guard.sent) == (0, 1)


async def test_the_guard_still_catches_the_other_word_of_such_a_name() -> None:
    guard = Guarded(StandIn())
    guard.protect(["9876543210"], ["Morning", "Kulkarni"])
    with pytest.raises(ProviderError):
        await ask(guard, MESSAGE | {"message": "this is Kulkarni, morning please"})
    with pytest.raises(ProviderError):
        await ask(guard, MESSAGE | {"message": "call 98765 43210 in the morning"})
    await ask(guard, MESSAGE | {"message": "morning please"})
    assert (guard.leaks, guard.sent) == (2, 1)
