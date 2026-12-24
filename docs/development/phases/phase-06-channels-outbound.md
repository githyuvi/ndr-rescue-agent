# Phase 06: Channels and outbound

**Status:** Not started. **Design:** LLD 09; LLD 07 §3.4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02, 05.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Channel port, registry, web chat and eval providers
- [ ] Inbound router with dedupe and the STOP fast path
- [ ] Template catalogue: en, hinglish, hi, ta
- [ ] Composer, guardrail, outbound gate
- [ ] Brand service, `cli seed-brands`

## Unit tests
- [ ] Every template renders in every language and script
- [ ] No template contains a promise
- [ ] Desk promise text is blocked in 4 languages
- [ ] Gate rules over a table of capabilities

## Integration tests
- [ ] Opt-out and takeover are read fresh at send time
- [ ] Exactly one STOP confirmation and one reminder
- [ ] Double submit creates one message

## Acceptance criteria
- [ ] Start-up fails if a template is missing
- [ ] Wording listed for native-speaker review

## Results
None yet.
