"""``python -m eval_harness.simulated``: the feed test, the chats, or the TMS alone (LLD 10 §3.13)."""

import argparse
import asyncio
import json
import logging
import sys
from collections import Counter
from contextlib import AsyncExitStack
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

from app.config import load_settings
from app.core.clock import IST, SystemClock
from app.llm.types import ProviderError
from app.outbound.composer import Catalogue as Templates
from app.understanding.gateway import build_provider
from eval_harness.llm import Guarded, StandIn
from eval_harness.replay import stack, usage
from tests.integration.fake_tms import FakeTms, Tenant

from . import feed, report
from .cases import Case, load_cases
from .catalogue import Catalogue
from .checks import check
from .play import play, record_of
from .times import at, monday_from

ROOT = Path(__file__).resolve().parents[2]
MAX_CALLS = 8_000  # a full run needs about 5,000


class Budget:
    """One spending cap for all stacks of a run. The same prompt is paid for once (temperature 0)."""

    def __init__(self, inner, max_calls: int, *, reuse: bool) -> None:
        self.name, self.model, self.spec = inner.name, inner.model, inner.spec
        self._inner, self._left, self._reuse = inner, max_calls, reuse
        self._answers: dict[tuple[str, str], object] = {}
        self.paid = 0  # calls the provider answered (billed or not usable)
        self.refused = 0  # calls the provider turned away: they do not use up the cap

    async def complete_json(self, *, system: str, user: str, schema: dict, timeout_s: float):
        key = (system, user)
        if self._reuse and key in self._answers:
            return self._answers[key]
        if self._left <= 0:
            raise ProviderError("misconfigured")
        try:
            answer = await self._inner.complete_json(
                system=system, user=user, schema=schema, timeout_s=timeout_s
            )
        except ProviderError as exc:
            if exc.usage is not None:  # answered, so billed
                self._left -= 1
                self.paid += 1
            else:
                self.refused += 1
            raise
        except BaseException:  # cancelled by the call's timeout, or ours
            self.refused += 1
            raise
        self._left -= 1
        self.paid += 1
        if self._reuse:
            self._answers[key] = answer
        return answer


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval_harness.simulated", description=__doc__)
    parser.add_argument("what", choices=("chats", "feed", "serve"))
    parser.add_argument("--live", action="store_true", help="the real model from .env (billed)")
    parser.add_argument("--date", type=date.fromisoformat, help="starts on the first Monday from here")
    parser.add_argument("--only", help="comma-separated case IDs or groups")
    parser.add_argument("--source", choices=("new", "existing"))
    parser.add_argument("--parallel", type=int, default=6)
    parser.add_argument("--retries", type=int, default=2, help="failed live chats are played again")
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--port", type=int, default=8099, help="serve only")
    parser.add_argument("--events", type=Path, default=ROOT / "local" / "ndr_events.jsonl")
    parser.add_argument("--out", type=Path, default=ROOT / "local" / "eval_harness")
    return parser.parse_args()


def _parallel_for(provider, wanted: int) -> int:
    """Fewer chats at once for a rate-limited model, so that no queued call waits out its timeout.

    The client starts one call every 60/limit seconds, so ``n`` chats each waiting on a call queue for up
    to (n - 1) intervals. Two intervals are kept free for the call itself and for the turn's other work.
    """
    rpm = provider.spec.limits.requests_per_minute
    if not rpm:
        return wanted
    fits = max(1, int(provider.spec.retry.call_timeout_s * rpm / 60) - 2)
    if wanted > fits:
        print(f"--parallel {wanted} lowered to {fits}: {provider.model} allows {rpm} calls a minute")
    return min(wanted, fits)


def _chosen(cases: list[Case], args: argparse.Namespace) -> list[Case]:
    if args.only:
        names = set(args.only.split(","))
        cases = [c for c in cases if c.id in names or c.group in names]
    if args.source:
        cases = [c for c in cases if (c.ndr is None) == (args.source == "new")]
    if not cases:
        raise SystemExit("error: no case matches")
    return cases


async def _costs(stacks: list) -> dict:
    used = [await usage(s.db) for s in stacks]
    names = ("calls", "input_tokens", "output_tokens", "cache_hit_tokens")
    totals = {k: sum(getattr(u, k) for u in used) for k in names}
    return totals | {
        "mean_latency_ms": sum(u.latency_ms for u in used) // max(totals["calls"], 1),
        "prompts_with_customer_data": sum(s.provider.leaks for s in stacks),
        "cost_usd": [round(sum(getattr(u, k) for u in used), 6) for k in ("cost_usd_low", "cost_usd_high")],
    }


async def chats(args: argparse.Namespace, cases: list[Case], catalogue: Catalogue, provider, monday) -> dict:
    templates = Templates.load()
    waiting = list(reversed(cases))
    done: dict[str, tuple] = {}
    async with AsyncExitStack() as stacks:
        built = [
            await stacks.enter_async_context(stack(Guarded(provider), start=at(monday)))
            for _ in range(min(args.parallel, len(cases)))
        ]

        async def work(s) -> None:
            while waiting:
                case = waiting.pop()
                record = record_of(case, catalogue)
                preferred = (record.get("customer") or {}).get("preferred_language")
                played = await play(s, case, catalogue, monday)
                findings = check(case, played, templates, preferred=preferred) if case.expect else []
                again = 0  # how many more tries passed: the score counts the first one only
                for attempt in range(2, args.retries + 2 if args.live and findings else 2):
                    other = await play(s, case, catalogue, monday, attempt)
                    again += not check(case, other, templates, preferred=preferred)
                done[case.id] = (case, record, played, findings, again)

        await asyncio.gather(*(work(s) for s in built))
        cost = await _costs(built)
    rows = [done[case.id] for case in cases]
    results = [
        {
            "id": case.id,
            "source": "existing" if case.ndr is not None else "new",
            "group": case.group,
            "language": case.lang,
            "level": case.level,
            "llm_calls": played.llm_calls,
            "findings": [asdict(f) for f in findings],
            "passed_when_repeated": again,
        }
        for case, _, played, findings, again in rows
        if case.expect
    ]
    keys = Templates.load().templates
    used = report.coverage([r[2] for r in rows], list(next(iter(keys.values()))))
    title = f"Simulated eval: {len(results)} chats, {'live model' if args.live else 'stand-in model'}"
    total = report.summary(results)
    subtitle = f"Start {at(monday).astimezone(IST):%a %d %b %Y, %H:%M} IST. "
    subtitle += f"Passed {total['overall']['passed']} of {total['overall']['total']}."
    page = report.page(title, subtitle, [r[:4] for r in rows])
    name = f"simulated-chats-{provider.model}.html" if args.live else "simulated-chats.html"
    (args.out / name).write_text(page, encoding="utf-8")
    return total | {"coverage": used, "llm": cost, "results": results}


async def load(args: argparse.Namespace, catalogue: Catalogue, provider, monday) -> dict:
    start = at(monday)
    async with stack(Guarded(provider), start=start, own_key=feed.OWN) as s:
        result = await feed.load(s, catalogue, start)
        return result | {"llm": await _costs([s])}


async def serve(args: argparse.Namespace, catalogue: Catalogue) -> None:
    """Every key gets its own copy of the 4,000 NDRs, with fresh times, as in the real sandbox."""
    clock = SystemClock()
    fake = FakeTms(clock)

    def tenant(_: str) -> Tenant:
        fresh = Tenant(0, "")
        for event in catalogue.all():
            fresh.load(event.at(clock.now()))
        return fresh

    fake.on_new_key = tenant
    await fake.start(args.port)
    print(f"simulated TMS on {fake.url} with {len(catalogue.all())} NDRs. Any key works. Ctrl+C stops it.")
    await asyncio.Event().wait()


def show(what: str, result: dict) -> None:
    if what == "feed":
        print(f"\n{result['passed']}/{result['events']} NDRs as expected: {result['stored']} stored, "
              f"{result['parked']} unusable, {result['feed_requests']} feed requests, loaded in "
              f"{result['virtual_minutes_to_load']} virtual minutes")  # fmt: skip
        for name, t in result["families"].items():
            if t["passed"] < t["total"]:
                print(f"  {name:<24}{t['passed']:>5}/{t['total']}")
        for text, count in Counter(w["problem"] for w in result["wrong"]).most_common(12):
            print(f"  {count:>5} x {text}")
    else:
        for name, table in result["by"].items():
            print(f"\n{name}")
            for key, t in table.items():
                print(f"  {key:<22}{t['passed']:>5}/{t['total']:<5}{t['passed'] / t['total']:>7.0%}")
        t = result["overall"]
        print(f"\nOVERALL {t['passed']}/{t['total']}, critical: {result['critical']}")
        for r in result["results"]:
            if r["findings"]:
                again = f" [passed {r['passed_when_repeated']} repeats]" if r["passed_when_repeated"] else ""
                print(f"  FAIL {r['id']}{again}: " + "; ".join(f["text"] for f in r["findings"]))
        print("targets: " + ("; ".join(result["missed_targets"]) or "met"))
    print("llm:", json.dumps(result["llm"]))


def main() -> None:
    args = _arguments()
    cases = load_cases()
    catalogue = Catalogue.build(args.events, [c.new_event for c in cases if c.new_event])
    if args.what == "serve":
        try:
            asyncio.run(serve(args, catalogue))
        except KeyboardInterrupt:
            return
    logging.disable(logging.ERROR)  # the report is the output
    monday = monday_from(args.date or datetime.now(IST).date())
    inner = build_provider(load_settings()) if args.live else StandIn()
    # the feed repeats its reasons; a chat that is played again must ask the model again
    provider = Budget(inner, args.max_calls, reuse=args.what == "feed")
    args.out.mkdir(parents=True, exist_ok=True)
    if args.what == "chats":
        args.parallel = _parallel_for(provider, args.parallel)
    if args.what == "feed":
        result = asyncio.run(load(args, catalogue, provider, monday))
    else:
        result = asyncio.run(chats(args, _chosen(cases, args), catalogue, provider, monday))
    result = {
        "mode": "live" if args.live else "stand-in (checks the harness, it is not a score)",
        "model": f"{provider.name}/{provider.model}",
        "start_monday": monday.isoformat(),
        "paid_calls": provider.paid,
        "refused_calls": provider.refused,
    } | result
    kind = f"live-{provider.model}" if args.live else "stand-in"
    path = args.out / f"simulated-{args.what}-{kind}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    show(args.what, result)
    print(f"start: {monday} (repeat this run with --date {monday})\nreport: {path}")
    sys.exit(1 if args.live and result.get("missed_targets") else 0)


if __name__ == "__main__":
    main()
