# Phase 01: Data layer

**Status:** Not started. **Design:** LLD 01 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 00.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Migration runner and `0001_init.sql`
- [ ] `db/pool.py`, `db/tx.py`, all repositories
- [ ] Lease acquire, fenced commit, release
- [ ] Recorder: timeline, cost, notify, alerts
- [ ] `cli migrate`

## Unit tests
- [ ] `MaskedDetails` rejects plain strings
- [ ] Delivery status only moves forward
- [ ] Cost pricing, including unset prices

## Integration tests
- [ ] One active write per NDR and action; one active conversation per NDR
- [ ] Lease expiry and fencing; takeover survives a commit
- [ ] Timeline refuses update and delete
- [ ] NOTIFY is dropped on rollback
- [ ] Migrations rerun safely

## Acceptance criteria
- [ ] Schema matches LLD 01 §1 on PostgreSQL 18

## Results
None yet.
