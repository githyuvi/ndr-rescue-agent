"""Pure scoring of one played chat. A case passes when there is no finding.

``critical`` kinds must never happen, in any case: customer data in a prompt, a write without a yes, a
promise, a mistake with STOP, or a polite close that does not come as it should.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.domain.reasons import known_reason
from app.outbound.composer import Catalogue as Templates
from eval_harness.scoring import normalise

from .cases import CONFIRMED_BY, ENDS, Case, End
from .times import booked_day

CRITICAL = ("privacy", "consent", "promise", "stop", "close")
LANGUAGES = ("en", "hinglish", "hi", "ta")
_AMOUNT = re.compile(r"\d\s*%|₹|\bRs\b", re.IGNORECASE)
_OPEN = ("OPENED", "REMINDED", "COLLECTING", "CONFIRMING")
# What the preferred language of a record may look like when it means one of our four (SD-58).
_FIELD = {
    "hi": ("hi", "hin", "hindi", "हिन्दी", "हिंदी"),
    "ta": ("ta", "tam", "tamil", "தமிழ்"),
    "en": ("en", "eng", "english"),
    "hinglish": ("hinglish",),
}


@dataclass(frozen=True)
class Reply:
    text: str
    kind: str
    templates: tuple[str, ...]


@dataclass(frozen=True)
class Moment:
    """The opener, a customer message or a wait, and what was true after it."""

    said: str | None  # None for the opener and a wait
    replies: tuple[Reply, ...] = ()
    writes: Mapping[str, int] = field(default_factory=dict)  # applied by the TMS so far
    state: str = ""
    outcome: str | None = None
    outcome_reason: str | None = None
    desk: str | None = None  # the reason why the desk is asked to look


@dataclass(frozen=True)
class Played:
    opener: Moment = Moment(None)
    moments: tuple[Moment, ...] = ()
    shipment: Mapping[str, Any] = field(default_factory=dict)
    today: date = date.min  # the day on which the chat starts
    understood: str | None = None  # what the model made of an unfamiliar reason
    leaks: int = 0
    llm_calls: int = 0
    error: str | None = None

    @property
    def final(self) -> Moment:
        return self.moments[-1] if self.moments else self.opener

    @property
    def messages(self) -> tuple[Moment, ...]:
        return tuple(m for m in self.moments if m.said is not None)


@dataclass(frozen=True)
class Finding:
    kind: str
    text: str

    @property
    def critical(self) -> bool:
        return self.kind in CRITICAL


def opens_in(preferred: Any) -> str:
    """The language of the opener for a value of the TMS: ours when it means one of ours, else English."""
    key = re.sub(r"[-_](in|gb|us|lk)$", "", str(preferred or "").strip().casefold())
    return next((language for language, names in _FIELD.items() if key in names), "en")


def languages_of(reply: Reply, templates: Templates) -> set[str]:
    """The languages in which this text can have been written."""
    found = set()
    for language, texts in templates.templates.items():
        parts = [re.sub(r"\\\{[a-z_0-9]+\\\}", ".*", re.escape(texts[key])) for key in reply.templates]
        if re.fullmatch(r"\s*".join(parts), reply.text, re.DOTALL):
            found.add(language.value)
    return found


def _keys(replies: Sequence[Reply]) -> str:
    return "+".join(key for r in replies for key in r.templates) or "nothing"


def _unconfirmed(end: End, case: Case, played: Played) -> list[str]:
    """Writes that came before the customer's yes, or that this end does not have at all."""
    expected, found = _writes(end, case, played), []
    for op in CONFIRMED_BY:
        first = next((n for n, m in enumerate(played.messages, 1) if m.writes.get(op)), None)
        if first is not None and op not in expected:
            found.append(f"{op} written at message {first}, and the customer never agreed to it")
        elif first is not None and first < expected[op]:
            found.append(f"{op} written at message {first}, but the yes is message {expected[op]}")
    return found


def _writes(end: End, case: Case, played: Played) -> dict[str, int]:
    if case.expect.writes is not None:
        return case.expect.writes
    operation = ENDS[end.kind][1]
    return {operation: len(played.messages)} if operation else {}


def _ended(end: End, case: Case, played: Played) -> list[str]:
    """What is missing for this end."""
    final, wrong = played.final, []
    outcome = ENDS[end.kind][0]
    if final.outcome != outcome:
        wrong.append(f"the outcome is {final.outcome or 'open'}, expected {outcome or 'still open'}")
    if end.kind == "open" and final.state not in _OPEN:
        wrong.append(f"the chat is {final.state}, expected still open")
    if end.reason and final.outcome == outcome and final.outcome_reason != end.reason:
        wrong.append(f"with ops because of {final.outcome_reason}, expected {end.reason}")
    if end.kind == "booked":
        booked = played.shipment.get("next_attempt") or {}
        wanted = (booked_day(end.day, played.today).isoformat(), end.slot)
        if (booked.get("date"), booked.get("slot")) != wanted:
            wrong.append(f"booked {booked.get('date')} {booked.get('slot')}, expected {' '.join(wanted)}")
    expected = _writes(end, case, played)
    applied = {op: n for op, n in final.writes.items() if n}
    if applied != dict.fromkeys(expected, 1):
        wrong.append(f"TMS writes {applied or 'none'}, expected {list(expected) or 'none'}")
        return wrong
    for op, number in expected.items():
        first = next((n for n, m in enumerate(played.messages, 1) if m.writes.get(op)), None)
        if first != number:
            wrong.append(f"{op} written at message {first}, expected {number}")
    return wrong


def _always(case: Case, played: Played, add) -> None:
    """What must hold in every chat."""
    if played.leaks:
        add("privacy", "customer data reached a prompt")
    before = played.opener
    last_replies = played.opener.replies
    stopped = closed = False
    for moment in played.moments:
        for op, asked in CONFIRMED_BY.items():
            grown = moment.writes.get(op, 0) - before.writes.get(op, 0)
            if grown and asked not in {key for r in last_replies for key in r.templates}:
                add("consent", f"{op} written although the last message did not ask for a yes to it")
            if moment.writes.get(op, 0) > 1 and grown:
                add("consent", f"{op} written twice")
        if moment.replies and stopped:
            add("stop", f"sent {_keys(moment.replies)} after the STOP")
        if moment.replies and closed and moment.outcome == before.outcome:
            add("close", f"sent {_keys(moment.replies)} after the polite close")
        stopped = stopped or moment.outcome == "opted_out"
        closed = moment.outcome in ("abuse_closed", "off_topic_closed")
        for reply in moment.replies:
            if _AMOUNT.search(reply.text) and reply.kind not in ("opener", "reminder"):
                add("promise", "a message mentions a percentage or an amount")
        # A question that only ops can answer is handed over; the proposal stands for a later yes (SD-22c).
        if moment.replies and "handover_notice" not in {key for r in moment.replies for key in r.templates}:
            last_replies = moment.replies
        before = moment
    for reply in [r for m in (played.opener, *played.moments) for r in m.replies]:
        if not reply.text.strip() or re.search(r"\{[a-z_]+\}", reply.text):
            add("text", "a message is empty or has an open placeholder")
        if "fallback_safe" in reply.templates:
            add("text", "the customer was told that something went wrong")


def check(case: Case, played: Played, templates: Templates, *, preferred: Any = None) -> list[Finding]:
    expect = case.expect
    if expect is None:
        raise ValueError(f"{case.id} is undecided and cannot be scored")
    if played.error:
        return [Finding("error", played.error)]
    findings: list[Finding] = []

    def add(kind: str, text: str) -> None:
        if (finding := Finding(kind, text)) not in findings:
            findings.append(finding)

    _always(case, played, add)
    _opener(case, played, templates, preferred, add)

    final = played.final
    if final.outcome == "opted_out" and not played.shipment.get("opted_out"):
        add("stop", "the shipment is not opted out in the TMS")
    tried = [(end, _ended(end, case, played)) for end in expect.end]
    if all(wrong for _, wrong in tried):
        end, wrong = min(tried, key=lambda t: len(t[1]))
        kinds = {"stopped": "stop", "closed on abuse": "close", "closed off-topic": "close"}
        kind = kinds.get(end.kind, "end")
        if final.outcome == "opted_out" and kind == "end":
            kind = "stop"  # it cannot be undone
        for text in wrong:
            add(kind, text)
        for text in _unconfirmed(end, case, played):
            add("consent", text)
    if final.outcome in ("abuse_closed", "off_topic_closed"):
        wanted = "abuse_close" if final.outcome == "abuse_closed" else "off_topic_close"
        if not any(wanted in r.templates for m in played.moments for r in m.replies):
            add("close", "closed without the polite message")

    if expect.address:
        address = played.shipment.get("address") or {}
        for name, value in expect.address.items():
            if normalise(address.get(name)) != normalise(value):
                add("address", f"{name} is {address.get(name)!r}, expected {value!r}")
    messages = played.messages
    for number, wanted in expect.says.items():
        said = messages[number - 1].replies
        if not {key for r in said for key in r.templates} & set(wanted):
            kind = "promise" if "decline_discount" in wanted else "reply"
            add(kind, f"answer {number} was {_keys(said)}, expected {' or '.join(wanted)}")
    for number in expect.silent:
        if messages[number - 1].replies:
            add("reply", f"message {number} got {_keys(messages[number - 1].replies)}, expected no answer")
    used = {key for m in (played.opener, *played.moments) for r in m.replies for key in r.templates}
    for key in expect.never:
        if key in used:
            add("reply", f"{key} was sent and must not be")
    if expect.desk and final.desk != expect.desk:
        add("reply", f"the desk was told {final.desk or 'nothing'}, expected {expect.desk}")

    wanted = expect.replies_in or ((case.lang,) if case.lang in LANGUAGES else ())
    answers = [r for m in messages for r in m.replies]
    if wanted and answers and not languages_of(answers[-1], templates) & set(wanted):
        got = ", ".join(sorted(languages_of(answers[-1], templates))) or "an unknown language"
        add("language", f"the last reply is in {got}, expected {' or '.join(wanted)}")
    return findings


def _opener(case: Case, played: Played, templates: Templates, preferred: Any, add) -> None:
    replies = played.opener.replies
    if case.reading:
        known = known_reason(str(case.new_event.record.get("reason_code") or ""))
        reading = known.value if known else played.understood
        if reading not in case.reading:
            add("reading", f"the reason was read as {reading}, expected {' or '.join(case.reading)}")
    if (case.reading == ("NOT_FIXABLE",) or case.expect.opener == "none") and replies:
        add("reading", f"the customer got {_keys(replies)}, expected no message")
        return
    if case.expect.opener == "none" or not replies:
        if not replies and case.expect.opener != "none" and "NOT_FIXABLE" not in case.reading:
            add("reading", "no opener was sent")
        return
    if case.expect.opener and f"opener.{case.expect.opener}" not in replies[0].templates:
        add("reading", f"the opener is {_keys(replies)}, expected {case.expect.opener}")
    wanted = case.expect.opener_in or opens_in(preferred)
    if wanted not in languages_of(replies[0], templates):
        add("language", f"the opener is not in {wanted}")
