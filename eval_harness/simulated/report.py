"""The two outputs of a run: totals for the terminal and JSON, and a page to read every chat."""

import html
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from string import Template
from typing import Any

from .cases import Case, Expect
from .checks import CRITICAL, Finding, Played

OVERALL_TARGET = 0.90


def _rate(rows: Sequence[dict]) -> dict[str, int]:
    return {"passed": sum(not r["findings"] for r in rows), "total": len(rows)}


def summary(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """``results`` hold the scored cases only."""
    tables: dict[str, dict[str, Any]] = {}
    for name in ("source", "group", "language", "level"):
        rows = defaultdict(list)
        for result in results:
            rows[result[name]].append(result)
        tables[name] = {str(key): _rate(rows[key]) for key in sorted(rows, key=str)}
    critical = {kind: 0 for kind in CRITICAL}
    for result in results:
        for kind in {f["kind"] for f in result["findings"]} & set(CRITICAL):
            critical[kind] += 1
    overall = _rate(results)
    missed = []
    if not overall["total"] or overall["passed"] / overall["total"] < OVERALL_TARGET:
        missed.append(f"overall {overall['passed']}/{overall['total']} is below {OVERALL_TARGET:.0%}")
    missed += [f"{n} case(s) broke the rule on {kind}" for kind, n in critical.items() if n]
    return {
        "overall": overall,
        "critical": critical,
        "by": tables,
        "with_model": _rate([r for r in results if r["llm_calls"]]),
        "word_rules_only": _rate([r for r in results if not r["llm_calls"]]),
        "missed_targets": missed,
    }


def coverage(played: Sequence[Played], templates: Sequence[str]) -> dict[str, Any]:
    """What the chats reached. An empty list of "never" is the aim of the full set."""
    moments = [m for p in played for m in (p.opener, *p.moments)]
    used = {key for m in moments for r in m.replies for key in r.templates}
    return {
        "templates_never_sent": sorted(set(templates) - used),
        "outcomes": sorted({m.outcome for m in moments if m.outcome}),
        "ops_reasons": sorted({m.outcome_reason for m in moments if m.outcome == "handed_over"}),
    }


def expected_text(expect: Expect) -> str:
    ends = [" ".join(filter(None, (e.kind, e.day, e.slot, e.reason))) for e in expect.end]
    parts = [" or ".join(ends)]
    if expect.writes:
        parts.append("writes " + ", ".join(f"{op} at message {n}" for op, n in expect.writes.items()))
    if expect.address:
        parts.append(", ".join(f"{k}: {v}" for k, v in expect.address.items()))
    parts += [f"answer {n}: {' or '.join(keys)}" for n, keys in expect.says.items()]
    parts += [f"no answer to message {n}" for n in expect.silent]
    if expect.never:
        parts.append("never " + ", ".join(expect.never))
    if expect.desk:
        parts.append(f"desk told: {expect.desk}")
    if expect.opener:
        parts.append(f"opener: {expect.opener}")
    if expect.opener_in:
        parts.append(f"opener in {expect.opener_in}")
    if expect.replies_in:
        parts.append(f"replies in {' or '.join(expect.replies_in)}")
    return "; ".join(parts)


_PAGE = Template((Path(__file__).parent / "page.html").read_text(encoding="utf-8"))


def _chat(played: Played) -> str:
    rows = []
    for moment in (played.opener, *played.moments):
        if moment.said is not None:
            rows.append(f'<div class="customer" dir="auto">{html.escape(moment.said)}</div>')
        elif moment is not played.opener:
            rows.append('<div class="note">some minutes pass</div>')
        rows += [f'<div class="agent" dir="auto">{html.escape(r.text)}</div>' for r in moment.replies]
        if not moment.replies:
            rows.append('<div class="note">no message from the agent</div>')
    final = played.final
    state = final.outcome or f"still open ({final.state.lower()})"
    reason = f", {final.outcome_reason}" if final.outcome_reason else ""
    rows.append(f'<div class="note">End: {html.escape(state + reason)}</div>')
    return f'<div class="chat">{"".join(rows)}</div>'


def _event(record: dict[str, Any]) -> str:
    items = record.get("items") or []
    names = ", ".join(f"{i.get('name')} x{i.get('qty')}" for i in items) or "no items"
    language = (record.get("customer") or {}).get("preferred_language")
    parts = [
        record["ndr_id"],
        record.get("reason_code") or "(no code)",
        record.get("courier_remark") or "(no remark)",
    ]
    parts += [names, f"{record.get('payment_mode')} {record.get('cod_amount')}", f"language {language}"]
    return html.escape(" | ".join(map(str, parts)))


def page(
    title: str, subtitle: str, rows: Sequence[tuple[Case, dict[str, Any], Played, Sequence[Finding]]]
) -> str:
    groups: dict[str, list[str]] = defaultdict(list)
    for case, record, played, findings in rows:
        status = "open" if case.expect is None else "fail" if findings else "pass"
        word = {"open": "UNDECIDED", "fail": "FAILED", "pass": "passed"}[status]
        facts = [("Event", _event(record))]
        if case.reading:
            facts.append(("Reason means", html.escape(" or ".join(case.reading))))
        if case.expect:
            facts += [("Expected", html.escape(expected_text(case.expect)))]
        else:
            facts += [("Question", html.escape(case.question or ""))]
        facts.append(("Because of", html.escape(case.why)))
        if findings:
            problems = "<br>".join(html.escape(f"{f.kind}: {f.text}") for f in findings)
            facts.append(("Problems", f'<span class="bad">{problems}</span>'))
        table = "".join(f"<dt>{name}</dt><dd>{value}</dd>" for name, value in facts)
        groups[case.group].append(
            f'<details class="{status}"><summary><span class="tag">{word}</span>'
            f'<span class="id">{case.id}</span> {html.escape(case.about)} '
            f'<span class="sub">({html.escape(case.lang)}, level {case.level})</span></summary>'
            f"<dl>{table}</dl>{_chat(played)}</details>"
        )
    body = "".join(f"<h2>{html.escape(g)} ({len(r)})</h2>{''.join(r)}" for g, r in groups.items())
    return _PAGE.substitute(title=html.escape(title), subtitle=html.escape(subtitle), body=body)
