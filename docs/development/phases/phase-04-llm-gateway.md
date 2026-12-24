# Phase 04: LLM gateway

**Status:** Done (Gemini not run against the real API). **Design:** LLD 06 §3.5–§3.8 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Wire schema, `from_wire` validation, versioned prompt
- [x] DeepSeek provider with thinking disabled (DEV-008)
- [x] Gemini provider, after checking the current SDK docs
- [x] Retry, cost records, alerts
- [x] `scripts/smoke-llm.sh` (explicit, real API)
- [x] Add a `callback_request` intent, so freely phrased "call me instead" messages also reach the desk (SD-34)

## Unit tests
- [x] Every validation rule, pass and fail
- [x] Invalid then valid; blank then valid; invalid twice; misconfigured; no time left
- [x] Provider error mapping

## Integration tests
- [x] Cost and timeline rows are written for each call

## Acceptance criteria
- [x] The gateway accepts only `MaskedText`
- [x] The smoke script returns valid output for one message per language

## Results
2026-12-24:

| Check | Result |
|---|---|
| Unit tests of this phase (`tests/unit/test_llm_*.py`) | 121 passed |
| Integration tests (`tests/integration/test_llm_gateway.py`) | 2 passed |
| Import contracts | 6 kept |
| `scripts/smoke-llm.sh`, `deepseek-flash` | 5 of 5 valid on the first attempt, all as expected (en, hinglish, hi, ta, callback_request) |
| Tokens and latency of those calls | about 2,500 input (2,304 cached from the second call on), 61 to 63 output; 649 to 947 ms |

Five easy messages say nothing about accuracy on hard ones; that is phase 12.

Not verified: `GeminiProvider` has no key and was only run against a mock transport with the real SDK.

Interfaces for later phases:
- `LlmGateway(provider, recorder, db, clock, settings).understand(inp, conversation=ConversationRef, deadline=Deadline)` returns `Understanding | GatewayError`. `build_provider(settings)` is imported from `app.understanding.gateway`.
- `UnderstandInput`, `Understanding`, `Schedule`, `Intent`, `RefusalReason`, `GatewayError` are in `app/understanding/schema.py`.
- `ConversationRef(conversation_id, tenant_ref, ndr_id, awb)` is in `app/core/records.py`.
- Phase 07 must treat `confidence < 0.5` as unclear (LLD 05 §3.7) and `intent = callback_request` like the `CallbackRequest` rule (SD-34).
- Do not call `understand` inside a database transaction: it opens its own.
