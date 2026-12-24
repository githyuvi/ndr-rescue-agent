# Phase 12: System verification

**Status:** Not started. **Design:** HLD §5.1; requirements §10.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** all.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] G1 harness over the 300 gold samples, with accuracy and cost
- [ ] PII canary, fault soak, `cli purge-raw-pii`
- [ ] CI workflow
- [ ] README, ARCHITECTURE and `.env.example` final pass

## Unit tests
- [ ] Harness scoring

## Integration tests
- [ ] 1,000 outcomes at 15% 5xx and 5% lost responses: no double effect
- [ ] No seeded PII in prompts, logs or timeline

## Acceptance criteria
- [ ] At least 90% outcome accuracy, and 100% on opt-out, no-promise and polite close
- [ ] A live DeepSeek run on a sample, reported separately from scripted runs
- [ ] Full regression passes; completion report written

## Results
None yet.
