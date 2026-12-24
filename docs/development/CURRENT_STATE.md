# Current state

**Updated:** 2026-12-24. **Phase:** 00–12 built. **Next:** open items below. **Branch:** `feat/phase-11-12` (00–10 merged to `main`; 11–12 in a PR).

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
| 11 | React frontend served by the web process |
| 12 | G1 harness, fault soak, PII canary, `purge-raw-pii`, CI workflow |

Results are in each phase file.

## Test results (2026-12-24)
`scripts/test-unit.sh`: 2980 passed, 21 frontend tests, 7 import contracts kept. `scripts/test-integration.sh`: 139 passed. `scripts/g1.sh`: 299/300 with the stand-in; a live DeepSeek sample 50/50.

## Local state
The dev database holds the 2000 sandbox NDRs from the phase 09 live check, with reminders queued. Starting the server again runs those jobs.

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39, SD-42 to SD-45, SD-47 and SD-48 are Proposed.
- The masker misses names and address words outside the known values, both before the LLM and in the purge.
- Not verified: Docker, CI on GitHub, Gemini, native-language wording, NDR closure and the sweep cycle live, writes to the live sandbox, Safari.
- LLM prices are not configured, so cost is null.
- Address parser: weak on unseen phrasing.
- No phase covers deployment.

## Next action
Review the PR. See [`COMPLETION_REPORT.md`](COMPLETION_REPORT.md).
