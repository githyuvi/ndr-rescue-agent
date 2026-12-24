# Phase 13: per-model LLM modules and USD cost

**Status:** Built 2026-12-24. **Decisions:** SD-49, DEV-031. **Design:** LLD 06 §3.6.

## Scope
- `app/llm/`: completion, usage, errors, retry, prompts, limits, pricing, and `registry.py`.
- `deepseek-flash` registered; Gemini removed; `LLM_PROVIDER` and `PRICE_LLM_*` removed.
- Cost stored and shown in US dollars as `{low, high}`; target $0.111 per rescue (₹10 at 90).
- Migration `0002` adds `cost_usd_low` and `cost_usd_high` and prices earlier rows. `cost_inr` stays, unused.

## Results (2026-12-24)
- `scripts/test-unit.sh`: 2967 passed, 21 frontend tests. `scripts/test-integration.sh`: 140 passed.
- `ruff` clean; 8 import contracts kept; frontend typecheck and build pass.
- `scripts/eval-harness.sh`: 299/300 with the stand-in (unchanged).
- One live call: 2501 input tokens (2304 cached), 61 output, $0.00007306 to $0.00014612.
- Running web process on a throwaway database: migrations applied, ready, login, `/api/metrics` in USD.

## Not done
- `deepseek-v4-pro` is not integrated: its request settings are untested.
- Limits are declared, not enforced. No backoff on 429.
- A call with no usage (timeout, 429) has no cost row, so totals can be slightly low.
- Not checked in a browser: the new cost columns and rows.
