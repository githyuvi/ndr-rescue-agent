# Phase 09: Ingestion and worker

**Status:** Not started. **Design:** LLD 03; LLD 04 §3.5–§3.7 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 03, 05, 07.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Poller, baseline, cursor tick, feed checks, rolling sweep
- [ ] Closure detection, TMS webhook
- [ ] `worker.py`: runner, poller, heartbeat, maintenance

## Unit tests
- [ ] Id pattern and order across a width change
- [ ] Sweep interval

## Integration tests
- [ ] 2,000 NDR baseline, then a new NDR
- [ ] Low id in the middle of the feed is found
- [ ] Pages shift without a missed NDR
- [ ] Two workers, one poller; takeover on failure
- [ ] Restart carries on from the cursor

## Acceptance criteria
- [ ] Web and worker run together through `server.sh`
- [ ] Live check: baseline of the real sandbox without a 429 (needs `TMS_API_KEY`)

## Results
None yet.
