# Phase 09: Ingestion and worker

**Status:** Done (2026-12-24). **Design:** LLD 03; LLD 04 §3.5–§3.7 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 03, 05, 07.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Poller, baseline, cursor tick, feed checks, rolling sweep
- [x] Closure detection, TMS webhook
- [x] `worker.py`: runner, poller, heartbeat, maintenance

## Unit tests
- [x] Id pattern and order across a width change
- [x] Sweep interval

## Integration tests
- [x] 2,000 NDR baseline, then a new NDR
- [x] Low id in the middle of the feed is found
- [x] Pages shift without a missed NDR
- [x] Two workers, one poller; takeover on failure
- [x] Restart carries on from the cursor

## Acceptance criteria
- [x] Web and worker run together through `server.sh`
- [x] Live check: baseline of the real sandbox without a 429 (needs `TMS_API_KEY`)

## Results
- Unit 2873 passed and integration 133 passed (whole project), 7 import contracts kept.
- Live check through `server.sh`: the sandbox reported 2000 open NDRs and 2000 were stored as backlog, in 40 pages over about 2.8 minutes, with no 429. A restart read 2 pages from the cursor. A webhook call led to a poll within 1 s. `worker_stale` was raised and cleared.
- Fixed during verification: a failing sweep page also delayed the cursor poll.
- Not checked live: NDR closure and the 15-minute sweep cycle (covered by integration tests).
- The baseline is slower than the LLD's 1.5–2 minutes because it is capped at 12 requests a minute.
- Deviations: DEV-025.
