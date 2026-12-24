# Phase 08: Web process and eval hooks

**Status:** Not started. **Design:** LLD 10 §3.8–§3.9, §4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 07.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] FastAPI app, error envelope, `/healthz`, `/readyz`
- [ ] Eval start and message routes
- [ ] `web.py` with one worker; `server.sh` starts it

## Unit tests
- [ ] Every error code and its envelope
- [ ] With the flag off, the paths are a plain 404

## Integration tests
- [ ] Contract bodies exactly as in requirements §10.2
- [ ] Repeat start returns the same conversation
- [ ] Restart gives `EVAL_SESSION_EXPIRED`
- [ ] STOP then silence

## Acceptance criteria
- [ ] A full conversation works through `curl` against the running server, with the write visible in the fake TMS

## Results
None yet.
