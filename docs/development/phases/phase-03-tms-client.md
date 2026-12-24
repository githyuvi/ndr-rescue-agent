# Phase 03: TMS client

**Status:** Not started. **Design:** LLD 02; LLD 07 §3.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Models, errors, client, retries, pagination
- [ ] PostgreSQL and in-memory limiters
- [ ] Eval key store and client factory
- [ ] `check_pincode` with cache
- [ ] Fake TMS server for the integration suite: rate limit, random 5xx, lost responses, replay

## Unit tests
- [ ] Read retries, 429 handling, single write attempt
- [ ] Keys never appear in repr, errors or logs
- [ ] Backoff stays in bounds and inside the deadline

## Integration tests
- [ ] 40 concurrent P2 requests admit exactly 12; P0 continues to 27
- [ ] `Retry-After` is shared between two limiter instances
- [ ] 500 mixed calls at 15% faults stay within 30 a minute

## Acceptance criteria
- [ ] All client calls work against the fake over HTTP
- [ ] A bad pincode format never reaches the TMS

## Results
None yet.
