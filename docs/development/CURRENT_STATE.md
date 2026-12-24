# Current state

**Updated:** 2026-12-24. **Phase:** 00–08 done. **Next:** 09. **Branch:** `feat/phase-7-8` (00–06 merged to `main`; 07–08 not committed).

## Done
| Phase | Delivered |
|---|---|
| 00 | Config, core types, crypto, logging, scripts, project PostgreSQL 18 cluster, Docker files |
| 01 | Migration `0001`, repositories, recorder, `cli migrate` |
| 02 | Dates, address parser, pincode format, script detection, code rules, PII masker |
| 03 | TMS client, both limiters, eval key store, pincode check, fake TMS |
| 04 | LLM gateway, DeepSeek and Gemini providers, prompt, `scripts/smoke-llm.sh` |
| 05 | Job queue and runner, ledger, execution, reconciliation, recovery |
| 06 | Channel port, web chat and eval providers, inbound router, templates, guardrail, gate, brands, `cli seed-brands` |
| 07 | `decide()`, flows, lease, `TurnService`, STOP plan, timers, desk actions, job handlers |
| 08 | FastAPI app, health, eval hooks, `python -m app.web` |

Results are in each phase file.

## Test results (2026-12-24)
`scripts/test-unit.sh`: 2808 passed, 7 import contracts kept. `scripts/test-integration.sh`: 103 passed, three runs in a row. Full conversations by `curl` against the running server passed.

## For phase 09
- Wire `JobRunner` with `register_write_handlers` (listener = `TurnService`), `register_send_handler` and `register_conversation_handlers`; `Maintenance` with `stale_send_sweep`. `app.web.build` shows how the services are built.
- The worker has no `EvalKeyStore`. Eval reminders and handovers need no TMS call, so it can run them.
- Ingestion creates conversations as `tests/integration/test_conversation.py::World.webchat` does, then enqueues `first_contact`.
- Heartbeat, `worker_stale`, and `scripts/server.sh start worker` (it starts `app/worker.py` once it exists).

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39, SD-42 and SD-43 are Proposed.
- Until the worker exists, no reminder, handover or retry job runs on the running server.
- A message that always fails to send gets a new job every 10 minutes with no final limit. Fix in phase 09.
- Not verified: Docker files, real TMS sandbox, Gemini, native-language wording, two processes sending one write at once.
- Address parser: weak on unseen phrasing (4 and 5 of 12 before generic fixes). Recheck in phase 12.
- `TMS_API_KEY` is not in `.env`; needed from phase 09.

## Next action
Phase 09 (ingestion and worker).
