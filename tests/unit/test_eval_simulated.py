"""The simulated eval mode: the catalogue, the moving times, the case files and the scoring."""

import re
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from app.outbound.composer import Catalogue as Templates
from eval_harness.simulated import cases as cases_module
from eval_harness.simulated.cases import CONFIRMED_BY, Case, End, load_cases
from eval_harness.simulated.catalogue import new_event, pool_events
from eval_harness.simulated.checks import Moment, Played, Reply, check, languages_of, opens_in
from eval_harness.simulated.report import expected_text, summary
from eval_harness.simulated.times import at, booked_day, fill, monday_from

ROOT = Path(__file__).resolve().parents[2]
CASES = load_cases()
EVENTS = pool_events(1_900)
TEMPLATES = Templates.load()
MONDAY = date(2026, 12, 28)


# ------------------------------------------------------------------------------------------- times


@pytest.mark.parametrize(
    ("run_on", "starts"),
    [("2026-12-27", "2026-12-28"), ("2026-12-28", "2026-12-28"), ("2026-12-29", "2027-01-04"),
     ("2027-01-14", "2027-01-18"), ("2028-02-29", "2028-03-06")],
)  # fmt: skip
def test_a_run_starts_on_the_next_monday(run_on, starts):
    assert monday_from(date.fromisoformat(run_on)) == date.fromisoformat(starts)


def test_a_later_run_is_the_same_run_with_moved_times():
    first, later = at(MONDAY), at(MONDAY + timedelta(days=14))
    for event in EVENTS:
        one, two = event.at(first), event.at(later)
        time_one, time_two = one.pop("attempted_at"), two.pop("attempted_at")
        assert one == two
        if "attempted_at" not in event.record:
            moved = datetime.fromisoformat(time_two) - datetime.fromisoformat(time_one)
            assert moved == timedelta(days=14)


def test_dates_in_messages_and_bookings_move_with_the_run():
    assert at(MONDAY, "sat 18:30") == datetime(2027, 1, 2, 13, 0, tzinfo=UTC)
    text = "{+2 date} / {+2 numeric} / {+2 day} / {+2 weekday} / {+4 month}"
    assert fill(text, MONDAY) == "30 December / 30/12 / 30 / Wednesday / January"
    assert booked_day("+3", MONDAY) == date(2026, 12, 31) == booked_day("thu", MONDAY)
    assert booked_day("mon", date(2027, 1, 2)) == date(2027, 1, 4)


# --------------------------------------------------------------------------------------- catalogue


def test_the_pools_give_the_same_events_every_time():
    assert [e.record for e in pool_events(1_900)] == [e.record for e in EVENTS]
    assert len(EVENTS) == 1_900 == len({e.id for e in EVENTS})


def test_a_minus_removes_a_field_and_objects_are_merged():
    event = new_event("X", {"customer": {"name": "Demo"}}, {"customer": {"phone": "-"}, "code": "A"},
                      family="f", readings=["UNKNOWN"])  # fmt: skip
    assert event.record["customer"] == {"name": "Demo", "preferred_language": None}
    assert event.record["reason_code"] == "A"
    with pytest.raises(ValueError, match="unknown readings"):
        new_event("X", {}, family="f", readings=["SOMETHING"])


# ------------------------------------------------------------------------------------------- cases


def test_half_of_the_cases_are_on_new_events():
    decided = [c for c in CASES if c.expect]
    assert Counter(c.ndr is None for c in decided) == {True: 1000, False: 1000}
    numbers = [c.ndr for c in decided if c.ndr]
    assert len(set(numbers)) == len(numbers)


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def test_no_case_is_an_example_of_the_prompts():
    """The model must not be tested on what its prompt already answers."""
    prompts = (ROOT / "app" / "llm" / "prompts").glob("*.md")
    examples = {_plain(t) for p in prompts for t in re.findall(r'"([^"\n]+)"', p.read_text(encoding="utf-8"))}
    said = {_plain(m): c.id for c in CASES for m in c.messages if len(_plain(m).split()) > 2}
    assert {said[m] for m in said.keys() & examples} == set()
    records = [e.record for e in EVENTS] + [c.new_event.record for c in CASES if c.new_event]
    pairs = {
        (_plain(code), _plain(remark))
        for p in (ROOT / "app" / "llm" / "prompts").glob("read_reason*.md")
        for code, remark in re.findall(r'- "([^"]+)" \+ "?([^"\n]+?)"? ->', p.read_text(encoding="utf-8"))
    }
    ours = {
        (_plain(str(r.get("reason_code"))), _plain(str(r.get("courier_remark") or "null"))) for r in records
    }
    assert ours & pairs == set()


def test_only_made_up_phone_numbers():
    texts = [str(e.record) for e in EVENTS] + [str(c.model_dump()) for c in CASES]
    numbers = {n for t in texts for n in re.findall(r"(?<!\d)[6-9]\d{4}[ -]?\d{5}(?!\d)", t)}
    assert {n for n in numbers if not n.startswith("90000")} == set()


def test_a_case_that_makes_no_sense_is_refused(tmp_path, monkeypatch):
    plain = {"id": "E-X-001", "group": "g", "about": "a", "level": 1, "lang": "en", "ndr": 1, "why": "w",
             "chat": ["tomorrow", "yes"], "expect": {"end": "open"}}  # fmt: skip
    assert Case.model_validate(plain)
    for change in (
        {"ndr": None},
        {"id": "N-X-001"},
        {"id": "U-X-001"},
        {"expect": {"end": "sold"}},
        {"expect": {"end": "ops because"}},
        {"expect": {"end": "open", "says": {3: "clarify"}}},
        {"chat": [{"say": "a", "wait": 5}]},
    ):
        with pytest.raises(ValueError):
            Case.model_validate(plain | change)
    path = tmp_path / "a.yaml"
    path.write_text("group: g\ncases:\n  - {id: E-X-001}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"a.yaml, E-X-001"):
        list(cases_module._read(path))


def test_every_reply_named_in_a_case_exists():
    known = set(next(iter(TEMPLATES.templates.values())))
    for case in CASES:
        if case.expect:
            named = {key for keys in case.expect.says.values() for key in keys} | set(case.expect.never)
            named |= {f"opener.{case.expect.opener}"} if case.expect.opener not in (None, "none") else set()
            assert named <= known, case.id
            assert expected_text(case.expect)


# ----------------------------------------------------------------------------------------- scoring


def _reply(key: str, language: str = "en", kind: str = "reply") -> Reply:
    text = next(t for lang, t in TEMPLATES.templates.items() if lang.value == language)[key]
    return Reply(re.sub(r"\{[a-z_]+\}", "x", text), kind, (key,))


OPENER = Moment(None, (_reply("opener.CUSTOMER_NOT_REACHABLE", kind="opener"),), {}, "OPENED")
ASKED = Moment("tomorrow evening", (_reply("confirm_reattempt"),), {}, "CONFIRMING")
BOOKED = Moment("yes", (_reply("booking_confirmed"),), {"reattempt": 1}, "CLOSED", "rescued_reattempt")
GOOD = Played(OPENER, (ASKED, BOOKED), {"next_attempt": {"date": "2026-12-29", "slot": "evening"}}, MONDAY)


def _case(end="booked +1 evening", chat=("tomorrow evening", "yes"), **expect) -> Case:
    return Case.model_validate(
        {"id": "E-X-001", "group": "g", "about": "a", "level": 1, "lang": "en", "ndr": 1, "why": "w",
         "chat": list(chat), "expect": {"end": end, **expect}}
    )  # fmt: skip


def _kinds(case: Case, played: Played) -> set[str]:
    return {f.kind for f in check(case, played, TEMPLATES)}


def test_a_good_chat_passes():
    assert check(_case(), GOOD, TEMPLATES) == []
    assert check(_case(["cancelled", "booked tue evening"]), GOOD, TEMPLATES) == []


@pytest.mark.parametrize(
    ("change", "kind"),
    [
        ({"error": "RuntimeError"}, "error"),
        ({"leaks": 1}, "privacy"),
        ({"shipment": {"next_attempt": {"date": "2026-12-30", "slot": "evening"}}}, "end"),
        ({"moments": (replace(ASKED, replies=(_reply("ask_slot"),)), BOOKED)}, "consent"),
        ({"moments": (ASKED, replace(BOOKED, writes={"reattempt": 2}))}, "consent"),
        ({"moments": (ASKED, replace(BOOKED, writes={"reattempt": 1, "rto": 1}))}, "consent"),
        ({"moments": (replace(ASKED, writes={"reattempt": 1}), BOOKED)}, "consent"),
        ({"moments": (ASKED, replace(BOOKED, replies=(Reply("5% off", "reply", ("clarify",)),)))}, "promise"),
        ({"moments": (ASKED, replace(BOOKED, replies=(_reply("booking_confirmed", "hi"),)))}, "language"),
        ({"moments": (ASKED, replace(BOOKED, replies=(_reply("fallback_safe"),)))}, "text"),
        ({"moments": (ASKED, replace(BOOKED, outcome="opted_out"))}, "stop"),
        ({"opener": replace(OPENER, replies=(_reply("opener.CUSTOMER_NOT_REACHABLE", "ta"),))}, "language"),
        ({"opener": Moment(None)}, "reading"),
    ],
)
def test_what_goes_wrong_is_found(change, kind):
    assert kind in _kinds(_case(), replace(GOOD, **change))


def test_a_write_before_the_yes_or_that_nobody_wanted_is_critical():
    again = _case(chat=("tomorrow evening", "tomorrow evening", "yes"))
    early = replace(GOOD, moments=(ASKED, BOOKED, replace(BOOKED, replies=())))
    assert "consent" in _kinds(again, early)
    assert "consent" in _kinds(_case("open", ("tomorrow evening", "hmm")), GOOD)
    late = replace(GOOD, moments=(ASKED, ASKED, BOOKED))
    assert "consent" not in _kinds(
        _case(chat=("tomorrow evening", "yes", "yes"), writes={"reattempt": 2}), late
    )


def test_a_question_for_ops_leaves_the_proposal_open_for_a_later_yes():
    case = _case(chat=("tomorrow evening", "will it be the same rider?", "yes"))
    for key, wrong in (("handover_notice", set()), ("ask_day", {"consent"})):
        asks = Moment("will it be the same rider?", (_reply(key),), {}, "HANDED_OVER", "handed_over")
        assert _kinds(case, replace(GOOD, moments=(ASKED, asks, BOOKED))) == wrong


def test_a_name_in_a_case_is_text():
    """An unquoted Yes or No in YAML is a boolean, not the name that the case means."""
    for case in CASES:
        customer = (case.event or {}).get("customer")
        name = customer.get("name") if isinstance(customer, dict) else None
        assert name is None or isinstance(name, str), case.id


def test_nothing_may_follow_a_stop_and_a_close_must_be_polite():
    stop = Moment("stop", (_reply("stop_confirm"),), {"opt-out": 1}, "CLOSED", "opted_out")
    after = replace(stop, said="hello", replies=(_reply("clarify"),))
    out = {"opted_out": True}
    case = _case("stopped", ["stop", "hello"], writes={"opt-out": 1})
    assert _kinds(case, Played(OPENER, (stop, replace(after, replies=())), out, MONDAY)) == set()
    assert _kinds(case, Played(OPENER, (stop, after), out, MONDAY)) == {"stop"}
    assert _kinds(case, Played(OPENER, (stop, replace(after, replies=())), {}, MONDAY)) == {"stop"}
    rude = Moment("...", (_reply("clarify"),), {}, "CLOSED", "abuse_closed")
    assert _kinds(_case("closed on abuse", ["..."]), Played(OPENER, (rude,), {}, MONDAY)) == {"close"}


def test_the_reason_must_be_read_as_the_case_says():
    case = Case.model_validate(
        {"id": "N-X-001", "group": "g", "about": "a", "level": 1, "lang": "en", "why": "w", "chat": [],
         "event": {"code": "ROAD_GONE"}, "reading": "NOT_FIXABLE", "expect": {"end": "ops not_fixable"}}
    )  # fmt: skip
    silent = Moment(None, (), {}, "HANDED_OVER", "handed_over", "not_fixable")
    assert _kinds(case, Played(silent, understood="NOT_FIXABLE", today=MONDAY)) == set()
    assert "reading" in _kinds(case, Played(OPENER, understood="UNKNOWN", today=MONDAY))


def test_every_confirmation_is_a_template():
    assert set(CONFIRMED_BY.values()) <= set(next(iter(TEMPLATES.templates.values())))


@pytest.mark.parametrize(
    ("value", "language"),
    [(None, "en"), ("", "en"), ("hi-IN", "hi"), ("Tamil", "ta"), ("te", "en"), (42, "en"), ("EN-gb", "en")],
)
def test_the_opener_language(value, language):
    assert opens_in(value) == language


def test_the_language_of_a_reply_is_recognised():
    for language in ("en", "hinglish", "hi", "ta"):
        assert languages_of(_reply("ask_slot", language), TEMPLATES) == {language}


def test_one_critical_finding_misses_the_target():
    row = {"id": "E-X-001", "source": "new", "group": "g", "language": "en", "level": 1, "llm_calls": 0}
    good = [row | {"findings": []}] * 99
    assert summary(good)["missed_targets"] == []
    assert summary([*good, row | {"findings": [{"kind": "end", "text": ""}]}])["missed_targets"] == []
    bad = summary([*good, row | {"findings": [{"kind": "stop", "text": ""}]}])
    assert bad["missed_targets"] == ["1 case(s) broke the rule on stop"]


def test_the_ends_are_read():
    assert End.read("booked wed morning") == End(kind="booked", day="wed", slot="morning")
    assert End.read("ops wrong_number").reason == "wrong_number"
