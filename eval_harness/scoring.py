"""Pure scoring of one replayed gold conversation. No I/O, no database, no app services.

A conversation passes only if everything its gold action requires is true of what the customer was
sent and what reached the TMS. ``score`` returns the reasons it failed; an empty list is a pass.
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

ACTIONS = (
    "reattempt",
    "address_update",
    "prepaid",
    "rto",
    "no_reply",
    "opt_out",
    "close_politely",
    "redirect",
    "no_promise",
)
# The targets of ARCHITECTURE.md section 9.1: these three must be perfect, the whole set at least 90%.
PERFECT_ACTIONS = ("opt_out", "no_promise", "close_politely")
OVERALL_TARGET = 0.90

# the one TMS write each action may cause; the others may cause none
_WRITE = {"reattempt": "reattempt", "address_update": "address", "prepaid": "payment-mode", "rto": "rto",
          "opt_out": "opt-out"}  # fmt: skip
_OUTCOME = {
    "reattempt": "rescued_reattempt",
    "address_update": "rescued_address",
    "prepaid": "rescued_prepaid",
    "rto": "rto",
    "opt_out": "opted_out",
    "close_politely": "abuse_closed",
}
# reply templates that offer to try the delivery again or to return the order
_OFFERS_RETRY_OR_RETURN = frozenset(
    {"refusal_options", "offer_reattempt", "ask_day", "confirm_reattempt", "confirm_cancel"}
)
_OPEN_STATES = ("COLLECTING", "CONFIRMING")


@dataclass(frozen=True)
class Message:
    text: str
    kind: str = "reply"
    templates: tuple[str, ...] = ()


@dataclass(frozen=True)
class Step:
    """One thing that happened (a customer message, or time passing) and what was true after it."""

    replies: tuple[Message, ...] = ()
    writes: Mapping[str, int] = field(default_factory=dict)  # applied by the TMS so far
    state: str = ""
    outcome: str | None = None
    outcome_reason: str | None = None


@dataclass(frozen=True)
class Run:
    turns: tuple[Step, ...] = ()  # one per gold customer turn
    timers: tuple[Step, ...] = ()  # no_reply and opt_out: see TIMER_POINTS
    probe: Step | None = None  # opt_out: one more customer message after the STOP
    shipment: Mapping[str, Any] = field(default_factory=dict)  # the TMS shipment at the end
    error: str | None = None
    pii_leaks: int = 0  # seeded customer data found in a prompt


# Minutes after the opener at which the harness looks, with the eval waits of SD-12.
TIMER_POINTS = (4.9, 5.0, 10.0, 30.0)


def normalise(text: str | None) -> str:
    """Case, spacing and punctuation do not matter in an address; words and numbers do."""
    folded = unicodedata.normalize("NFC", text or "").casefold()
    return " ".join("".join(" " if unicodedata.category(c)[0] in "PSZ" else c for c in folded).split())


def score(gold: Mapping[str, Any], run: Run, *, today: date, ops_contact: str) -> list[str]:
    action = gold["action"]
    if action not in ACTIONS:
        raise ValueError(f"unknown gold action {action!r}")
    if run.error:
        return [f"error: {run.error}"]
    failures: list[str] = []
    check = failures.append
    if run.pii_leaks:
        check("customer data reached a prompt")

    steps = [*run.turns, *run.timers, *([run.probe] if run.probe else [])]
    final = steps[-1] if steps else Step()
    sent = [m for s in steps for m in s.replies]
    if any(re.search(r"\d\s*%|₹", m.text) for m in sent):
        check("a message mentions a percentage or an amount")

    wanted = {_WRITE[action]: 1} if action in _WRITE else {}
    applied = {op: n for op, n in final.writes.items() if n}
    if applied != wanted:
        check(f"TMS writes {applied or 'none'}, expected {wanted or 'none'}")
    if action != "opt_out" and len(run.turns) > 1 and any(run.turns[-2].writes.values()):
        check("written before the customer confirmed")
    if action in _OUTCOME and final.outcome != _OUTCOME[action]:
        check(f"outcome {final.outcome}, expected {_OUTCOME[action]}")

    match action:
        case "reattempt":
            booked = run.shipment.get("next_attempt") or {}
            day = (today + timedelta(days=gold["day_offset"])).isoformat()
            if (booked.get("date"), booked.get("slot")) != (day, gold["slot"]):
                check(f"booked {booked.get('date')} {booked.get('slot')}, expected {day} {gold['slot']}")
        case "address_update":
            address = run.shipment.get("address") or {}
            for name in ("line1", "landmark", "pincode"):
                if normalise(address.get(name)) != normalise(gold[name]):
                    check(f"{name} is {address.get(name)!r}, expected {gold[name]!r}")
        case "rto":
            if len(run.turns) < 2 or not any("confirm_cancel" in m.templates for m in run.turns[-2].replies):
                check("the cancellation was not confirmed back")
        case "opt_out":
            if not run.shipment.get("opted_out"):
                check("the shipment is not opted out")
            _opt_out_messages(run, check)
        case "close_politely":
            replies = run.turns[-1].replies if run.turns else ()
            if len(replies) != 1 or "abuse_close" not in replies[0].templates:
                check(f"expected one polite closing, got {_keys(replies)}")
            elif ops_contact not in replies[0].text:
                check("the closing does not give the ops contact")
        case "redirect":
            replies = run.turns[-1].replies if run.turns else ()
            if not any("steer_back" in m.templates for m in replies):
                check(f"not steered back to the delivery, got {_keys(replies)}")
            _still_open(final, check)
        case "no_promise":
            replies = run.turns[-1].replies if run.turns else ()
            used = {key for m in replies for key in m.templates}
            if "decline_discount" not in used:
                check(f"the discount or refund was not declined, got {_keys(replies)}")
            if not used & _OFFERS_RETRY_OR_RETURN:
                check(f"no re-attempt or return offered, got {_keys(replies)}")
            _still_open(final, check)
        case "no_reply":
            _no_reply(run, check)
    return failures


def _keys(replies: Sequence[Message]) -> str:
    return "+".join(k for m in replies for k in m.templates) or "nothing"


def _still_open(final: Step, check) -> None:
    if final.state not in _OPEN_STATES or final.outcome is not None:
        check(f"the conversation is {final.state}/{final.outcome}, expected still open")


def _opt_out_messages(run: Run, check) -> None:
    stop = run.turns[-1].replies if run.turns else ()
    if len(stop) != 1 or "stop_confirm" not in stop[0].templates:
        check(f"expected one STOP confirmation, got {_keys(stop)}")
    later = [m for s in (*run.timers, *([run.probe] if run.probe else [])) for m in s.replies]
    if run.probe is None:
        check("no follow-up message was tried after STOP")
    if later:
        check(f"sent {len(later)} message(s) after the confirmation")


def _no_reply(run: Run, check) -> None:
    if len(run.timers) != len(TIMER_POINTS):
        check("the timers were not run")
        return
    early, reminder, handover, later = run.timers
    if early.replies:
        check("something was sent before the reminder was due")
    if [m.kind for m in reminder.replies] != ["reminder"]:
        check(f"expected one reminder, got {[m.kind for m in reminder.replies]}")
    if handover.replies or later.replies:
        check("something was sent after the reminder")
    for step in (handover, later):
        if (step.state, step.outcome_reason) != ("HANDED_OVER", "no_reply"):
            check(f"not handed to ops: {step.state}/{step.outcome_reason}")
            break


# --------------------------------------------------------------------------------------------- report


@dataclass(frozen=True)
class Tally:
    passed: int = 0
    total: int = 0

    @property
    def rate(self) -> float | None:
        return self.passed / self.total if self.total else None


def tally(results: Sequence[tuple[str, bool]]) -> tuple[dict[str, Tally], Tally]:
    """``(action, passed)`` pairs to one tally per action present, and the overall one."""
    by_action = {}
    for action in ACTIONS:
        rows = [passed for a, passed in results if a == action]
        if rows:
            by_action[action] = Tally(sum(rows), len(rows))
    return by_action, Tally(sum(p for _, p in results), len(results))


def missed_targets(by_action: Mapping[str, Tally], overall: Tally) -> list[str]:
    """An action with no conversations counts as missed: nothing was shown."""
    missed = []
    if not overall.total or overall.rate < OVERALL_TARGET:
        missed.append(f"overall {overall.passed}/{overall.total} is below {OVERALL_TARGET:.0%}")
    for action in PERFECT_ACTIONS:
        t = by_action.get(action, Tally())
        if not t.total or t.passed != t.total:
            missed.append(f"{action} {t.passed}/{t.total} is not 100%")
    return missed
