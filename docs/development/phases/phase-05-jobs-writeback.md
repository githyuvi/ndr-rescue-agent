# Phase 05: Jobs and write-back

**Status:** Not started. **Design:** LLD 04, LLD 08 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 03.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Queue, runner, backoff, dedupe, dead jobs
- [ ] Canonical payload, hash and key
- [ ] Ledger rules L1–L5, execute, settle, reconcile
- [ ] Background retry and full crash recovery (DEV-007)

## Unit tests
- [ ] Key and hash stability
- [ ] Every ledger rule
- [ ] Retry schedule and backoff

## Integration tests
- [ ] Lost response settles as a replay with one TMS effect
- [ ] Four lost responses settle by reading the shipment
- [ ] A forgotten key does not double-book
- [ ] Crash before the attempt, and after `sent`: both recover
- [ ] 8 claimers and 100 jobs: each runs once

## Acceptance criteria
- [ ] No double booking in any fault test
- [ ] Every write ends final, or pending with a job

## Results
None yet.
