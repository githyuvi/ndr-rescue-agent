# Current state

**Updated:** 2026-12-27. **Phase:** 00–13 built and merged to `main`; 14 approved, step 1 of 4 built. **Next:** phase 14 step 2.

## Done
| Phase | Delivered |
|---|---|
| 00 | Config, core types, crypto, logging, scripts, project PostgreSQL 18 cluster, Docker files |
| 01 | Migration `0001`, repositories, recorder, `cli migrate` |
| 02 | Dates, address parser, pincode format, script detection, code rules, PII masker |
| 03 | TMS client, both limiters, eval key store, pincode check, fake TMS |
| 04 | LLM gateway, providers, prompt, `scripts/smoke-llm.sh` |
| 05 | Job queue and runner, ledger, execution, reconciliation, recovery |
| 06 | Channel port, web chat and eval providers, inbound router, templates, guardrail, gate, brands, `cli seed-brands` |
| 07 | `decide()`, flows, lease, `TurnService`, STOP plan, timers, desk actions, job handlers |
| 08 | FastAPI app, health, eval hooks, `python -m app.web` |
| 09 | Ingestion (baseline, cursor, sweep, closure), TMS webhook, worker, heartbeat and monitor |
| 10 | Ops login, console API, chat API, SSE, metrics, brands, `cli seed-demo-users` |
| 11 | React frontend served by the web process |
| 12 | Eval harness (`eval_harness/`), fault soak, PII canary, `purge-raw-pii`, CI workflow |
| 13 | Per-model modules in `app/llm/`, USD cost ranges, migration `0002` |
| 14, step 1 | Feed records read and stored one by one, unusable ones parked with an alert, migration `0006` |

Results are in each phase file.

## Test results (2026-12-27)
`scripts/test-unit.sh`: 13121 passed, 30 frontend tests. `scripts/test-integration.sh`: 209 passed. `scripts/eval-harness.sh` (2026-12-24): 299/300 with the stand-in.

## Local state
The dev database holds the 2000 sandbox NDRs from the phase 09 live check, with reminders queued. Starting the server again runs those jobs.

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39, SD-42 to SD-45, SD-47 and SD-48 are Proposed.
- The masker misses names and address words outside the known values, both before the LLM and in the purge.
- Not verified: Docker, native-language wording, NDR closure and the sweep cycle live, writes to the live sandbox, Safari.
- Address parser: weak on unseen phrasing.
- No phase covers deployment. It is described in `DEPLOYMENT.md`.
- Ingestion still runs the ID cursor and forward sweep (DEV-033). It stores every usable record, but stays in slow full sweeps when it misses one. Phase 14 step 2 replaces it.

## Next action
Build phase 14 step 2 ([phase file](phases/phase-14-ingestion-redesign.md), design in LLD 03).
