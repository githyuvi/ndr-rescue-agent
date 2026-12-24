# Phase 03: TMS client

**Status:** Done (2026-12-24), not committed. **Design:** LLD 02; LLD 07 §3.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Models, errors, client, retries, pagination
- [x] PostgreSQL and in-memory limiters
- [x] Eval key store and client factory
- [x] `check_pincode` with cache
- [x] Fake TMS server for the integration suite: rate limit, random 5xx, lost responses, replay

## Unit tests
- [x] Read retries, 429 handling, single write attempt
- [x] Keys never appear in repr, errors or logs
- [x] Backoff stays in bounds and inside the deadline

## Integration tests
- [x] 40 concurrent P2 requests admit exactly 12; P0 continues to 27
- [x] `Retry-After` is shared between two limiter instances
- [x] 500 mixed calls at 15% faults stay within 30 a minute

## Acceptance criteria
- [x] All client calls work against the fake over HTTP
- [x] A bad pincode format never reaches the TMS

## Results
2026-12-24, on PostgreSQL 18:

| Check | Result |
|---|---|
| `scripts/test-unit.sh` | Passes: 932 tests; isolation, ruff and 6 import contracts |
| `scripts/test-integration.sh` | Passes: 33 tests (10 new), run three times in a row |

- The integration tests use virtual time shared by the client, the fake TMS (`tests/integration/fake_tms.py`) and the database. The test database gets its own `now()` on the search path, so `PgRateLimiter` runs its real SQL and nothing waits in real time.
- `check_pincode` is in `app/domain/pincode.py` (LLD 07). It takes the client, cache and database as arguments.
- `canonical_json` is in `app/tms/models.py`. Phase 05 must hash these bytes for the idempotency key.

Differences from the LLD (to record in `docs/deviations.md`):
- Write responses are a `ShipmentSnapshot` (no brand, amount or timeline), as the sandbox returns them.
- A key that is only blocked resumes at `blocked_until`, not at the next minute boundary.

Not verified: nothing was run against the real TMS, so the sandbox smoke test (LLD 02 §6) is still open. The TMS's rate window is assumed to be a fixed clock minute.
