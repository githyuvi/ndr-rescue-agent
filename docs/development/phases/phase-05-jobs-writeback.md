# Phase 05: Jobs and write-back

**Status:** Done (2026-12-24), not committed. **Design:** LLD 04, LLD 08 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 03.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Queue, runner, backoff, dedupe, dead jobs
- [x] Canonical payload, hash and key
- [x] Ledger rules L1–L5, execute, settle, reconcile
- [x] Background retry and full crash recovery (DEV-007)

## Unit tests
- [x] Key and hash stability
- [x] Every ledger rule
- [x] Retry schedule and backoff

## Integration tests
- [x] Lost response settles as a replay with one TMS effect
- [x] Four lost responses settle by reading the shipment
- [x] A forgotten key does not double-book
- [x] Crash before the attempt, and after `sent`: both recover
- [x] 8 claimers and 100 jobs: each runs once

## Acceptance criteria
- [x] No double booking in any fault test
- [x] Every write ends final, or pending with a job

## Results
2026-12-24, on PostgreSQL 18:

| Check | Result |
|---|---|
| `scripts/test-unit.sh` | Passes: 1118 tests, including phase 04's; isolation, ruff and 6 import contracts |
| `scripts/test-integration.sh` | 70 tests passed, repeated runs with no failure |

- Removing the read-before-retry rule (T8) makes the two tests that guard it fail, with a second post.
- The soak is 30 writes at 25% errors and 15% lost responses, not the 1,000-write nightly run of LLD 08 §6.

Interfaces for later phases:
- `app.writeback.executor.WriteBack`: `request`, `execute`, `resume`, `recover`. Read writes with `app.writeback.reads`.
- Result types are in `app/core/writes.py`, so the pure decision code can use them.
- `app.jobs.queue.JobQueue` and `Requeue`; `app.jobs.runner.JobRunner`; register handlers in one `dict[JobKind, Handler]` (`app.jobs.handlers.register_write_handlers` adds `write_retry` and `write_settled`).
- Phase 07 implements `WriteSettledListener.on_write_settled`.
- Phase 09 wires `JobRunner` and `Maintenance` into the worker and adds the heartbeat and the other sweeps.

Not verified: nothing was run against the real TMS.
