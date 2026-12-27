# Master plan: NDR Rescue Agent

**Status:** Phases 00–03 approved by the project owner and built on 2026-12-24. Phases 04–10 approved and built on 2026-12-24; 11–12 built on 2026-12-24. Phase 13 built on 2026-12-24. Phase 14 approved and built on 2026-12-27; its clean-up migration `0008` follows after the deploy.
**Sources:** [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md) → [`ARCHITECTURE.md`](../../ARCHITECTURE.md) → [`docs/lld/`](../lld/README.md). Business decisions: [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md).
**Progress:** [`CURRENT_STATE.md`](CURRENT_STATE.md). **Differences from the design:** [`docs/deviations.md`](../deviations.md) (DEV-xx).

If the documents and the code disagree, no level wins automatically: follow [`CLAUDE.md`](../../CLAUDE.md) §3.

## 1. Phases

| # | Phase | Delivers | Depends on | Requirements |
|---|---|---|---|---|
| [00](phases/phase-00-foundation.md) | Foundation | Python project, config, core types, crypto, logging, local PostgreSQL 18, scripts, Docker files | — | M6, engineering |
| [01](phases/phase-01-data-layer.md) | Data layer | Migrations, repositories, Recorder | 00 | M4 |
| [02](phases/phase-02-domain-understanding.md) | Domain rules and code understanding | Dates, address parser, script and rule detection, PII masker | 00 | M3, M6, B2, B3 |
| [03](phases/phase-03-tms-client.md) | TMS client | Client, both limiters, eval key store, pincode check | 01, 02 | M2, B2 |
| [04](phases/phase-04-llm-gateway.md) | LLM gateway | LLM providers, prompt, validation, cost | 01, 02 | M3, M6 |
| [05](phases/phase-05-jobs-writeback.md) | Jobs and write-back | Queue, runner, ledger, outbox, reconciliation | 01, 03 | M2, M4 |
| [06](phases/phase-06-channels-outbound.md) | Channels and outbound | Channel port, catalogue in 4 languages, guardrail, gate, brand config | 01, 02, 05 | M3, M6, G2, B3 |
| [07](phases/phase-07-conversation-engine.md) | Conversation engine | `decide()`, flows, `TurnService`, STOP plan, timers | 02–06 | M3, M4 |
| [08](phases/phase-08-eval-api.md) | Web process and eval hooks | **First runnable slice:** `/api/eval/*`, health | 07 | §10.2 hooks |
| [09](phases/phase-09-ingestion-worker.md) | Ingestion and worker | Poller, sweep, worker process, heartbeat, maintenance | 03, 05, 07 | M2, M3 |
| [10](phases/phase-10-console-chat-api.md) | Console and chat API | Auth, console, chat, SSE, metrics, brands | 08, 09 | M5, G2 |
| [11](phases/phase-11-frontend.md) | Frontend | React app: customer chat and ops console | 10 | M5 |
| [12](phases/phase-12-verification.md) | System verification | Gold replay (G1), fault soak, PII canary, live sandbox run, final docs | all | G1, all |
| [13](phases/phase-13-llm-modules.md) | Model modules and USD cost | `app/llm/`, pricing ranges, migration `0002` | 04, 10, 12 | G1, §2.1 |
| [14](phases/phase-14-ingestion-redesign.md) | Ingestion redesign (4 steps, one session each) | One bad record never blocks a page; tail poll, backward sweep, catch-up after downtime; migrations `0006` and `0007`, later `0008` | 09, PR #25 | M2, M3 |

The eval hooks come before the console because they carry the hidden-conversation, TMS and write-back scoring, and they exercise the whole core without a browser.

## 2. Rules for every phase

1. Read the phase file and the LLD sections it cites.
2. Implement, then write unit tests, then integration tests.
3. Run `scripts/test-unit.sh` and `scripts/test-integration.sh` separately. From phase 08 on, also check over real HTTP with `scripts/server.sh`.
4. Fix the code, never the assertion, unless the test contradicts the design. In that case record a DEV entry.
5. Update the phase file, `CURRENT_STATE.md`, `docs/deviations.md`, and README, ARCHITECTURE or `.env.example` as `CLAUDE.md` requires.

A phase is done when both suites pass, its acceptance criteria are met, its deviations are recorded and its documents are updated. Commits happen only when the project owner asks.

## 3. Test isolation

| | `tests/unit/` | `tests/integration/` |
|---|---|---|
| Needs | Nothing running | PostgreSQL 18, and a fault-injecting fake TMS served over real HTTP |
| TMS and LLM | In-process stubs (`httpx.MockTransport`, stub provider) | Fake TMS server, scripted LLM provider |
| Fixtures | Own `conftest.py` | Own `conftest.py`, own throwaway database |

Neither suite imports the other, and there is no shared `tests/fakes/` (DEV-002). A check in `scripts/test-unit.sh` enforces this. No automated test calls DeepSeek or the real TMS; those are separate, explicit smoke scripts.

## 4. Environment

| Need | State on this machine (2026-12-24) | Plan |
|---|---|---|
| PostgreSQL 18 | 18.7 installed through Homebrew, not running | A **separate project cluster** in `local/pgdata` (gitignored) on port 5433. Your Homebrew clusters are not touched. |
| Python 3.12 | Only 3.13 installed; `uv` 0.13 present | `uv` downloads 3.12 |
| Node | 26.7 | Used for the Vite build |
| Docker | **Not installed** | `Dockerfile` and `docker-compose.yml` are written but **cannot be verified here** until Docker is available (DEV-003) |
| `LLM_API_KEY` | Works against DeepSeek; `deepseek-flash` exists | — |
| `DATABASE_URL` | Placeholder | `setup.sh` fills it in, only while it is a placeholder |
| `PII_ENCRYPTION_KEY` | Missing | `setup.sh` generates it if absent, and never replaces it |
| `TMS_API_KEY` | Set to a fresh sandbox tenant | — |
| `WHATSAPP_*` in `.env` | Unused (SD-16) | Ignored. You can delete them. |

Scripts: `setup.sh` (safe to rerun), `server.sh` (`start`, `stop`, `status`, for web and worker), `test-unit.sh`, `test-integration.sh`.

## 5. Problems found in the design

Checked against the 300 gold samples, the sandbox logs and the live DeepSeek API. Each has a proposed fix in [`docs/deviations.md`](../deviations.md).

| DEV | Problem | Effect if built as written |
|---|---|---|
| 007 | A crash between committing a write and settling it leaves a row that no recovery step picks up | A confirmed customer outcome is lost |
| 006 | STOP during a human takeover is stored, but the turn ends before any TMS opt-out | Breaks the client's STOP rule |
| 005 | In the address flow only the exact word "STOP" is recognised, because the LLM is never called | "stop bhejna band karo" would be read as an address |
| 004 | The LLD keeps the marker in the landmark ("near SBI ATM"); the gold labels do not ("SBI ATM") | Landmark mismatches on address samples |
| 008 | DeepSeek reasons by default, and that counts against the 400-token cap | About 8 times the output tokens, with a risk of cut-off replies |
| 009 | The log filter's 6-digit rule also matches AWBs such as `DLVA43B100000` | Logs lose the ids needed for tracing |
| 011 | Several state and signal pairs have no rule, such as naming a day in the prepaid flow | The turn fails |

## 6. Questions for the project owner

1. **TMS key.** Create a fresh sandbox tenant (recommended: clean data and fresh NDR times), or reuse the one in `local/rescue-run/`, which already has test writes? Needed from phase 09's live check.
2. **SD-32 (proposed).** STOP during a takeover still runs the opt-out and sends the one confirmation. Accept?
3. **G1 eval harness.** The requirements list it; the LLD leaves it out. The plan includes a small one in phase 12. Keep it?
4. **LLM prices** (Q1). Answered by SD-49: in each model's pricing module, in USD.

## 7. Main risks

| Risk | Mitigation |
|---|---|
| Hidden conversations are phrased more freely than the gold set | Paraphrase sets for parser and rules; a small live DeepSeek accuracy run in phase 12 |
| A gold "+2 days" can fall on a Sunday, which is not bookable | The harness runs on a fixed Monday-to-Thursday clock |
| Docker and hosting are unverified (Q12) | Stated as open; hosting needs a proxy timeout of at least 40 s (H3) |
| Tamil and Hindi wording has had no native review | Flagged for review in phase 06 |
