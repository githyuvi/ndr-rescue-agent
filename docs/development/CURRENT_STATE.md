# Current state

**Updated:** 2026-12-27. **Phase:** 00–14 built and merged to `main`. **Next:** deploy phase 14.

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
| 14 | Feed records stored one by one, unusable ones parked with an alert; new poller (tail poll, backward sweep, catch-up after downtime); ingestion simulation; migrations `0006` to `0008` |

Results are in each phase file.

## Test results (2026-12-27)
`scripts/test-unit.sh`: 13203 passed, 30 frontend tests. `scripts/test-integration.sh`: 246 passed, 9 skipped (whole simulated days, run with `--full-simulation`). `scripts/eval-harness.sh`: 299/300 with the stand-in. `scripts/eval-harness.sh simulated chats --live`: 1,353/1,500 (90.2%) in 6 min 28 s for 0.21 US dollars, with 17 critical findings, of which nine came from wrong cases or a too strict check, corrected since. The full set has not been played again after the correction.

## Local state
The dev database holds the open sandbox NDRs (2,024 after the phase 14 live check), with reminders queued. Starting the server again runs those jobs.

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39, SD-42 to SD-45, SD-47 and SD-48 are Proposed.
- Simulated eval ([report](../EVAL_REPORT.md)): six critical findings of the full run are real: a booking without a yes (E-SHAPE-010, N-BOTH-002), a STOP in the address flow that is not seen (N-WORDS-038), an opt-out not in the TMS at the end of the chat after a rate limit (N-TMS-044), and a name that the masker misses (N-PEOPLE-026, N-PEOPLE-038). The largest group outside DEV-034 is text that the masker takes for an address, so that the model never sees it (20 chats). The most lost rescues come from a new address that is not saved, because only a short yes in our four languages counts there (12).
- SD-66 to SD-68, SD-70 to SD-76 and SD-78 are decided but not built (DEV-034); the project owner said not to build anything now (2026-12-27). The problems found by the pilot are not fixed: a booking without a yes (E-SHAPE-010), a rate-limit wait of 20 to 33 s during a write ends with ops (N-TMS-001), filler words in line 1, plain sentences in the address flow, a clock range, a past date, and the language after STOP.
- The masker misses names and address words outside the known values, both before the LLM and in the purge.
- Not verified: Docker, native-language wording, Safari.
- Address parser: weak on unseen phrasing.
- No phase covers deployment. It is described in `DEPLOYMENT.md`.
- Dev and production are shut down (project owner, 2026-12-27). Bring them back with the phase 14 code only: after migration `0008` an earlier version cannot run (`DEPLOYMENT.md` §3).

## Next action
Deploy phase 14 ([phase file](phases/phase-14-ingestion-redesign.md)) to dev, then production, when the project owner asks for it.
