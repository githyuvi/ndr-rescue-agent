"""``python -m eval_harness``: replay, score, report. Use scripts/eval-harness.sh."""

import argparse
import asyncio
import json
import logging
import sys
from dataclasses import asdict
from pathlib import Path

from app.api.metrics import COST_PER_RESCUE_TARGET_USD
from app.config import load_settings
from app.core.clock import IST
from app.domain.brands import DEMO_OPS_CONTACT
from app.understanding.gateway import build_provider

from .clock import START
from .dataset import load_jsonl, pick_ndr, stratified
from .llm import Guarded, NoModel, StandIn
from .replay import replay, stack, usage
from .scoring import missed_targets, score, tally

ROOT = Path(__file__).resolve().parents[1]
MAX_LIVE_SAMPLE = 50
MAX_LIVE_CALLS = 150


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="eval_harness", description="Accuracy on the gold conversations.")
    parser.add_argument("--live", action="store_true", help="the real provider from .env (billed)")
    parser.add_argument("--llm", choices=("stand-in", "none"), default="stand-in", help="without --live")
    parser.add_argument("--sample", type=int, help=f"stratified sample; --live: at most {MAX_LIVE_SAMPLE}")
    parser.add_argument("--seed", type=int, default=12)
    parser.add_argument("--only", help="comma-separated conversation ids")
    parser.add_argument("--conversations", type=Path, default=ROOT / "local" / "sample_conversations.jsonl")
    parser.add_argument("--events", type=Path, default=ROOT / "local" / "ndr_events.jsonl")
    parser.add_argument("--report", type=Path, help="JSON report (default: local/eval_harness/<mode>.json)")
    args = parser.parse_args()
    if args.live:
        args.sample = args.sample or MAX_LIVE_SAMPLE
        if args.sample > MAX_LIVE_SAMPLE:
            parser.error(f"a live run is billed: --sample is at most {MAX_LIVE_SAMPLE}")
    return args


async def run(args: argparse.Namespace) -> dict:
    gold = load_jsonl(args.conversations)
    events = load_jsonl(args.events)
    numbers = {row["conversation_id"]: n for n, row in enumerate(gold, 1)}
    if args.only:
        gold = [r for r in gold if r["conversation_id"] in args.only.split(",")]
    if args.sample:
        gold = stratified(gold, args.sample, seed=args.seed)

    env = load_settings()  # only the model settings are used; nothing of it is printed
    if args.live:
        provider = Guarded(build_provider(env), max_calls=MAX_LIVE_CALLS)
    else:
        provider = Guarded(StandIn() if args.llm == "stand-in" else NoModel())

    today = START.astimezone(IST).date()
    results = []
    async with stack(provider) as s:
        for row in gold:
            number = numbers[row["conversation_id"]]
            before = provider.calls
            done = await replay(s, row, pick_ndr(events, row, number), number)
            failures = score(row["gold"], done, today=today, ops_contact=DEMO_OPS_CONTACT)
            results.append(
                {
                    "id": row["conversation_id"],
                    "action": row["gold"]["action"],
                    "language": row["language"],
                    "llm_calls": provider.calls - before,
                    "failures": failures,
                    "rescued": any((t.outcome or "").startswith("rescued") for t in done.turns[-1:]),
                    "turns": row["customer_turns"],
                }
            )
        used = await usage(s.db)

    by_action, overall = tally([(r["action"], not r["failures"]) for r in results])
    without = [r for r in results if not r["llm_calls"]]
    priced = args.live and used.calls and used.priced == used.calls
    rescued = sum(r["rescued"] for r in results)
    total = {"low": used.cost_usd_low, "high": used.cost_usd_high}
    per_rescue = {k: v / rescued for k, v in total.items()} if priced and rescued else None
    target = float(COST_PER_RESCUE_TARGET_USD)
    missed = missed_targets(by_action, overall)
    if per_rescue and per_rescue["high"] > target:
        missed.append(f"cost per rescue up to ${per_rescue['high']:.6f}, target ${target}")
    return {
        "mode": "live" if args.live else args.llm,
        "model": f"{provider.name}/{provider.model}",
        "conversations": len(results),
        "distinct_customer_messages": len({t for r in results for t in r["turns"]}),
        "customer_messages": sum(len(r["turns"]) for r in results),
        "overall": asdict(overall),
        "by_action": {a: asdict(t) for a, t in by_action.items()},
        "without_model_call": {
            "passed": sum(not r["failures"] for r in without),
            "total": len(without),
        },
        "missed_targets": missed,
        "llm": {
            "calls": provider.calls,
            "sent_to_provider": provider.sent,
            "prompts_with_customer_data": provider.leaks,
            "input_tokens": used.input_tokens if args.live else None,
            "output_tokens": used.output_tokens if args.live else None,
            "cache_hit_tokens": used.cache_hit_tokens if args.live else None,
            "calls_without_usage": provider.sent - used.calls if args.live else None,
            "mean_latency_ms": used.latency_ms // used.calls if args.live and used.calls else None,
            "cost_usd": {k: round(v, 8) for k, v in total.items()} if priced else None,
            "cost_per_rescue_usd": per_rescue and {k: round(v, 8) for k, v in per_rescue.items()},
        },
        "rescued": rescued,
        "failures": [r for r in results if r["failures"]],
    }


def show(report: dict) -> None:
    sent, distinct = report["customer_messages"], report["distinct_customer_messages"]
    print(f"\nEval harness: {report['mode']} ({report['model']}), {report['conversations']} conversations")
    print(f"{sent} customer messages, {distinct} distinct")
    print(f"{'gold action':<16}{'passed':>8}{'total':>7}{'accuracy':>10}")
    for name, t in [*report["by_action"].items(), ("OVERALL", report["overall"])]:
        rate = t["passed"] / t["total"] if t["total"] else 0
        print(f"{name:<16}{t['passed']:>8}{t['total']:>7}{rate:>10.1%}")
    w = report["without_model_call"]
    print(f"conversations that never called the model: {w['passed']}/{w['total']} passed")
    print("llm:", json.dumps(report["llm"]))
    for failure in report["failures"][:25]:
        print(f"  FAIL {failure['id']} {failure['action']}/{failure['language']}: "
              f"{'; '.join(failure['failures'])}")  # fmt: skip
    if len(report["failures"]) > 25:
        print(f"  ... {len(report['failures']) - 25} more in the report")
    print("targets: " + ("; ".join(report["missed_targets"]) or "met"))


def main() -> None:
    args = _arguments()
    logging.disable(logging.ERROR)  # the report is the output
    report = asyncio.run(run(args))
    name = report["mode"] + (f"-{report['model'].split('/')[-1]}" if args.live else "")
    path = args.report or ROOT / "local" / "eval_harness" / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    show(report)
    print(f"report: {path}")
    sys.exit(1 if report["missed_targets"] else 0)


if __name__ == "__main__":
    main()
