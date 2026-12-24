# Current state

**Updated:** 2026-12-24. **Phase:** 00–06 done. **Next:** 07. **Branch:** `feat/phase-4-6` (00–03 merged to `main`; 04–06 not committed).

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

Results are in each phase file.

## Test results (2026-12-24)
`scripts/test-unit.sh`: 1546 passed, 7 import contracts kept. `scripts/test-integration.sh`: 83 passed, three runs in a row. One earlier run during phase 04 took over 3 minutes without a summary line; cause unknown, not seen again.

## For phase 07
- Interfaces: phase files 04–06. LLD 05 needs the `callback_request` handling (§3.7).
- `on_write_settled` must be safe to call for a result already applied.
- Lock the conversation row before the contact row, or it can deadlock with the gate.
- `decide()` describes writes as `(action, dict)` and replies as `ReplySpec`.
- STOP writes the opt-out only, never an RTO (SD-41).

## Open
- Proposed deviations await the project owner (see `docs/deviations.md`).
- SD-35 to SD-39 are Proposed.
- A message that always fails to send gets a new job every 10 minutes with no final limit. Fix in phase 09.
- Not verified: Docker files, real TMS sandbox, Gemini, native-language wording, two processes sending one write at once.
- Address parser: weak on unseen phrasing (4 and 5 of 12 before generic fixes). Recheck in phase 12.
- `TMS_API_KEY` is not in `.env`; needed from phase 09.

## Next action
Phase 07 (conversation engine), then 08 (first runnable slice).
