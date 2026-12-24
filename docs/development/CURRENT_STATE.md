# Current state

**Updated:** 2026-12-24. **Phase:** 00–10 done. **Next:** 11. **Branch:** `feat/phase-9-10` (00–08 merged to `main`; 09–10 not committed).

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
| 09 | Ingestion (baseline, cursor, sweep, closure), TMS webhook, worker, heartbeat and monitor |
| 10 | Ops login, console API, chat API, SSE, metrics, brands, `cli seed-demo-users` |

Results are in each phase file.

## Test results (2026-12-24)
`scripts/test-unit.sh`: 2873 passed, 7 import contracts kept. `scripts/test-integration.sh`: 133 passed. Web and worker ran through `server.sh` against the dev sandbox.

## For phase 11
- API contracts: LLD 10. Demo logins are in the README.
- Chat SSE sets `event:` only for `resync`. Console writes, including login, need the `Origin` header.
- A thread appears only after its opener is delivered (DEV-012).

## Local state
The dev database holds the 2000 sandbox NDRs from the live check, with reminders queued. Starting the server again runs those jobs.

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39 and SD-42 to SD-45 are Proposed.
- Not verified: Docker files, Gemini, native-language wording, NDR closure and the sweep cycle live, two processes sending one write at once.
- Address parser: weak on unseen phrasing (4 and 5 of 12 before generic fixes). Recheck in phase 12.
- No phase covers deployment.

## Next action
Phase 11 (frontend).
