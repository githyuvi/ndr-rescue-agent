# Phase 08: Web process and eval hooks

**Status:** Done (2026-12-24). **Design:** LLD 10 §3.8–§3.9, §4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 07.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] FastAPI app, error envelope, `/healthz`, `/readyz`
- [x] Eval start and message routes
- [x] `web.py` with one worker; `server.sh` starts it

## Unit tests
- [x] Every error code and its envelope
- [x] With the flag off, the paths are a plain 404

## Integration tests
- [x] Contract bodies exactly as in requirements §10.2
- [x] Repeat start returns the same conversation
- [x] Restart gives `EVAL_SESSION_EXPIRED`
- [x] STOP then silence

## Acceptance criteria
- [x] A full conversation works through `curl` against the running server, with the write visible in the fake TMS

## Results
2026-12-24:

| Check | Result |
|---|---|
| `tests/unit/test_api.py` | 14 passed |
| Integration tests (shared with phase 07) | Passed |
| `curl` against `scripts/server.sh start web`, with the fake TMS and a throwaway database | An address conversation and a Hinglish reschedule followed by STOP: both writes and the opt-out visible in the fake TMS, then silence; no errors in the log and no address, phone or key |

- The reschedule used real DeepSeek with synthetic text (first turn 0.95 s; other turns under 30 ms).
- Code: `app/api/`, `app/web.py`. Differences from the design: DEV-024.
- **Limit:** there is no worker yet, so the no-reply reminder and handover do not fire on the running server until phase 09.
- Not verified: the real TMS sandbox, Docker, a hosted deployment.
