# Phase 04: LLM gateway

**Status:** Not started. **Design:** LLD 06 §3.5–§3.8 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Wire schema, `from_wire` validation, versioned prompt
- [ ] DeepSeek provider with thinking disabled (DEV-008)
- [ ] Gemini provider, after checking the current SDK docs
- [ ] Retry, cost records, alerts
- [ ] `scripts/smoke-llm.sh` (explicit, real API)
- [ ] Add a `callback_request` intent, so freely phrased "call me instead" messages also reach the desk (SD-34)

## Unit tests
- [ ] Every validation rule, pass and fail
- [ ] Invalid then valid; blank then valid; invalid twice; misconfigured; no time left
- [ ] Provider error mapping

## Integration tests
- [ ] Cost and timeline rows are written for each call

## Acceptance criteria
- [ ] The gateway accepts only `MaskedText`
- [ ] The smoke script returns valid output for one message per language

## Results
None yet.
