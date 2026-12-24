# Phase 01: Data layer

**Status:** Done, 2026-12-24. **Design:** LLD 01 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 00.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Migration runner and `0001_init.sql`
- [x] `db/pool.py`, `db/tx.py`, all repositories
- [x] Lease acquire, fenced commit, release
- [x] Recorder: timeline, cost, notify, alerts
- [x] `cli migrate`

## Unit tests
- [x] `MaskedDetails` rejects plain strings
- [x] Delivery status only moves forward
- [x] Cost pricing, including unset prices

## Integration tests
- [x] One active write per NDR and action; one active conversation per NDR
- [x] Lease expiry and fencing; takeover survives a commit
- [x] Timeline refuses update and delete
- [x] NOTIFY is dropped on rollback
- [x] Migrations rerun safely

## Acceptance criteria
- [x] Schema matches LLD 01 §1 on PostgreSQL 18

## Results
2026-12-24, on PostgreSQL 18:

| Check | Result |
|---|---|
| `scripts/test-unit.sh` | Passes (864 tests, including phase 02's; isolation, ruff, 6 import contracts) |
| `scripts/test-integration.sh` | 23 tests passed |
| `scripts/setup.sh` on the project cluster | Applied `0001`; second run "up to date"; 20 tables |

Notes for later phases:
- Row models, `ConversationChanges`, `LeaseGrant`, `NewJob`, `StopPlan` and `TimelineSpec` are in `app/core/records.py`, so the pure decision code can use them.
- `ConversationRepo.insert` and `WriteRepo.insert` return None on the uniqueness indexes and leave the transaction usable.
- `JobRepo.claim` counts the attempt; call `kill_exhausted` before it.
- The eval key store has no table: grader keys stay in web process memory (LLD 02 §2).
- `cli purge-raw-pii` (LLD 01 §3.6) and its test are not built; they are not in this phase's tasks.
