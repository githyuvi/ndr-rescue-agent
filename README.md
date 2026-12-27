# ndr-rescue-agent

An agent which solves the RTO (return-to-origin) problem for Dellivery by rescuing failed deliveries (NDR). Built for the Accio India AI Open 2026-27 Hackathon.

**What it does.** About 18% of Dellivery's cash-on-delivery orders fail the first attempt. The agent reads each failed delivery (NDR) from the transport management system (TMS), starts a web chat with the customer in English, Hindi, Hinglish or Tamil, collects the fix (new slot, corrected address with a pincode check, landmark, switch to prepaid), confirms it back, and writes the result to the TMS. Ops staff watch every conversation in a console and can take over.

**How it is built.** Python 3.12, FastAPI and PostgreSQL 18 for the web process and a worker; React for the customer chat and the ops console; DeepSeek Flash for understanding the customer, with fixed rules for dates, addresses, STOP and abuse; deployed on Railway. Design: [`ARCHITECTURE.md`](ARCHITECTURE.md).

**What is next.** Native-speaker review of the Hindi and Tamil wording, a check of live TMS write-backs under a week of real traffic, and the outbound voice call (B1, out of scope for now, SD-17).

## Requirement coverage

Each brief item, where it is designed, where the code is and which tests cover it. Status and caveats are in [Feature status](#feature-status).

| Item | Design | Code | Tests |
|------|--------|------|-------|
| M1 Discovery note | [`docs/discovery.md`](docs/discovery.md) | n/a | n/a |
| M2 TMS client: retries, backoff, rate limit, pagination, idempotent writes | [LLD 02](docs/lld/02-tms-client.md), [LLD 08](docs/lld/08-write-back.md) | `app/tms/`, `app/ingestion/`, `app/writeback/` | `tests/unit/test_tms_client.py`, `test_writeback.py`; `tests/integration/test_tms.py`, `test_writeback.py`, `test_fault_soak.py` |
| M3 Conversation agent | [LLD 05](docs/lld/05-conversation-engine.md), [LLD 06](docs/lld/06-understanding-llm.md) | `app/conversation/`, `app/understanding/`, `app/outbound/` | `tests/unit/test_decide.py`, `test_templates.py`; `tests/integration/test_conversation.py`, `test_end_to_end.py` |
| M4 Write-back and per-shipment timeline | [LLD 08](docs/lld/08-write-back.md), [LLD 01](docs/lld/01-data-model.md) | `app/writeback/`, `app/recorder/` | `tests/unit/test_recorder.py`; `tests/integration/test_writeback.py` |
| M5 Ops console: list, filters, conversation view, takeover, metrics | [LLD 10](docs/lld/10-http-api.md) | `app/api/console.py`, `app/api/metrics.py`, `frontend/src/console/` | `tests/unit/test_console.py`; `tests/integration/test_console.py`, `test_frontend.py` |
| M6 Safety: PII masking, no promises, STOP | [ARCHITECTURE.md §7](ARCHITECTURE.md), [LLD 06](docs/lld/06-understanding-llm.md), [LLD 09](docs/lld/09-customer-channels.md) | `app/understanding/masker.py`, `app/outbound/guardrail.py`, `app/core/logging.py` | `tests/unit/test_masker.py`, `test_gate.py`; `tests/integration/test_pii_canary.py` |
| G1 Eval harness and cost per rescue | [LLD 10 §3.10](docs/lld/10-http-api.md), [`docs/EVAL_REPORT.md`](docs/EVAL_REPORT.md) | `eval_harness/` | `tests/unit/test_eval_harness_scoring.py`, `test_eval_simulated.py` |
| G2 Per-brand config | [LLD 07 §3.4](docs/lld/07-domain-rules.md) | `app/domain/brands.py`, `app/api/brands.py` | `tests/integration/test_console.py`, `test_outbound.py` |
| B1 Outbound voice call | Out of scope (SD-17) | n/a | n/a |
| B2 Pincode serviceability check | [LLD 07 §3.3](docs/lld/07-domain-rules.md) | `app/domain/pincode.py` | `tests/unit/test_pincode_check.py` |
| B3 Replies in Hindi and Tamil script | [LLD 06](docs/lld/06-understanding-llm.md), [LLD 09](docs/lld/09-customer-channels.md) | `app/outbound/templates/`, `app/understanding/script.py` | `tests/unit/test_templates.py` |
| Required eval endpoints | [LLD 10](docs/lld/10-http-api.md) | `app/api/eval.py` | `tests/integration/test_end_to_end.py` |

## Repository map

| Path | Contents |
|------|----------|
| `app/` | Backend: `api/` (HTTP), `conversation/` (state machine), `understanding/` and `llm/` (reading the customer), `domain/` (dates, addresses, pincodes, brands), `outbound/` (replies and safety), `tms/`, `ingestion/`, `writeback/`, `jobs/`, `db/`, `recorder/` |
| `frontend/` | Customer chat and ops console (React) |
| `eval_harness/` | Accuracy and cost checks on the 300 samples and on simulated chats |
| `tests/` | Unit and integration tests; CI runs them in `.github/workflows/ci.yml` |
| `docs/` | `discovery.md`, `lld/` (module design), `EVAL_REPORT.md`, `deviations.md`, `development/` (build plan and phase files) |
| `scripts/` | Setup, server, test and demo scripts |
| Root documents | `PROJECT_REQUIREMENTS.md`, `STAKEHOLDERS_SIMULATION.md` (decisions, SD-nn), `ARCHITECTURE.md`, `DEPLOYMENT.md`, `COST_ANALYSIS.md`, `AI_USAGE_LOG.md` |

Try the live system: open `/chat` or `/console` on the deployed host (the link is submitted separately), sign in with a [test login](#test-logins), or call the [eval hooks](#trying-the-eval-hooks) on that host.

## Setup

Local development on macOS. Run all commands from the repository root. Set up one of two ways, then [start the app](#start-the-app). Both do the same steps.

### Option A: `setup.sh`

```bash
scripts/setup.sh
```

It runs steps 1 to 7 of the manual setup: it installs only what is missing and asks for your keys in the terminal (keys are not shown as you type; press Enter to skip one). It is safe to run again: what is already there is kept (see [Running setup again](#running-setup-again)).

### Option B: manual setup

#### Step 1: Install the prerequisites

Run each check. Install only if the check fails or shows an older version.

| Prerequisite | Check | Install |
|--------------|-------|---------|
| [Homebrew](https://brew.sh) (only to install the others) | `brew --version` | `/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"` |
| [`uv`](https://docs.astral.sh/uv/) (it installs Python 3.12) | `uv --version` | `brew install uv` |
| PostgreSQL 18 | `"$(brew --prefix postgresql@18)/bin/postgres" --version` | `brew install postgresql@18` |
| Node.js 22.12 or later with npm | `node --version && npm --version` | `brew install node` |

#### Step 2: Create your `.env` file

```bash
[ -f .env ] || (umask 077 && cp .env.example .env)
```

#### Step 3: Add your keys to `.env`

| Variable | What to put |
|----------|-------------|
| `TMS_BASE_URL` | URL of the TMS API |
| `TMS_API_KEY` | Your TMS tenant key |
| `LLM_API_KEY` | Your DeepSeek API key |

Leave the database URL and encryption key as they are: step 6 fills them in. Never commit `.env`.

#### Step 4: Install the Python dependencies

```bash
uv sync
```

#### Step 5: Create the database

A PostgreSQL cluster for this project only, in `local/pgdata` on port 5433. Run this once:

```bash
export LC_ALL=en_US.UTF-8
PG_BIN="$(brew --prefix postgresql@18)/bin"
mkdir -p local/pgdata
"$PG_BIN/initdb" -D local/pgdata -U ndr --auth=trust --encoding=UTF8
printf "\nport = 5433\nlisten_addresses = 'localhost'\nunix_socket_directories = ''\n" >> local/pgdata/postgresql.conf
"$PG_BIN/pg_ctl" -D local/pgdata -l local/postgres.log -w start
"$PG_BIN/createdb" -h localhost -p 5433 -U ndr ndr_rescue
```

#### Step 6: Add the database settings, tables and demo data

```bash
uv run python scripts/env_setup.py .env postgresql://ndr@localhost:5433/ndr_rescue
uv run python -m app.cli migrate
uv run python -m app.cli seed-brands
uv run python -m app.cli seed-demo-users
```

#### Step 7: Build the web pages

```bash
(cd frontend && npm ci && npm run build)
```

### Running setup again

By default nothing is replaced: values in `.env`, the database and its data are kept, and only missing packages and new database migrations are added. The six demo logins are reset to the passwords below.

To delete something and create it again, add a flag (they can be combined):

| Flag | Deletes and creates again | Manual equivalent of the delete |
|------|---------------------------|---------------------------------|
| `--fresh-db` | The project database, **with all its data** | `scripts/server.sh stop --db && rm -rf local/pgdata` |
| `--fresh-packages` | `.venv`, `frontend/node_modules`, `frontend/dist` (not `uv`, PostgreSQL or Node.js) | `scripts/server.sh stop && rm -rf .venv frontend/node_modules frontend/dist` |
| `--fresh-env` | `.env`, so your keys are asked for again | `scripts/server.sh stop && rm .env` |

```bash
scripts/setup.sh --fresh-db
```

The script stops the app and asks you to confirm before deleting. With `--fresh-env` alone, `PII_ENCRYPTION_KEY` is kept, because the database cannot be read without it; if you do this manually, copy that line into the new `.env`. After deleting by hand, do steps 2 to 7 again.

### Start the app

```bash
scripts/server.sh start
```

`start`, `restart` and `status` print the customer chat, ops console and API addresses while the web process is running.

### Open it in your browser

| Page | Address | Sign in with |
|------|---------|--------------|
| Customer chat | http://127.0.0.1:8000/chat | A customer phone number from the NDR data |
| Ops console | http://127.0.0.1:8000/console | A [demo login](#test-logins) |

On the first start, loading the open NDRs takes about 4 minutes for 2000.

### Stop the app

```bash
scripts/server.sh stop --db
```

## Tests

| Command | What it does |
|---------|--------------|
| `scripts/test-unit.sh` | Unit and frontend tests, lint and import rules |
| `scripts/test-integration.sh` | Integration tests; needs the database from [Setup](#setup) |
| `scripts/eval-harness.sh` | Accuracy on the 300 gold samples (needs `local/`); add `--live --sample 50` to use DeepSeek (billed) |
| `scripts/eval-harness.sh simulated chats --live` | 2,000 scripted chats, from sensible to gibberish, on our own simulated TMS with 4,000 NDRs (needs `local/`, billed). Latest result: [eval report](docs/EVAL_REPORT.md). `simulated feed` tests loading and first contact; `simulated serve` runs the TMS alone |
| `scripts/smoke-llm.sh` | Optional: a few real DeepSeek calls with synthetic messages (billed) |

## Deployment

Two public environments on Railway, dev and production, each with its own web, worker and database. Deploys are made from a terminal with `railway up`; a git push deploys nothing. Each environment's settings live in the local, gitignored files `.env.dev` and `.env.prod`. Steps, settings and troubleshooting are in [`DEPLOYMENT.md`](DEPLOYMENT.md). The public URLs are not in this repository.

## More details

- **Database steps alone:** `.venv/bin/python -m app.cli migrate`, `seed-brands` or `seed-demo-users`.
- **Without `TMS_API_KEY`:** the worker runs jobs but does not ingest NDRs, and customers cannot sign in to chat.
- **Frontend development:** `npm run dev` in `frontend/` proxies `/api` to port 8000.
- **APIs:** under `/api/` (see [LLD 10](docs/lld/README.md)). Console `POST` and `PUT` calls, including login, need an `Origin` header matching the server.
- **API docs:** Swagger UI at `/docs` (schema at `/openapi.json`), only when `APP_ENV=development`. That is the default, so set `APP_ENV=production` on any deployment. The page loads its scripts from a public CDN.
- **Health checks:** `/healthz` and `/readyz`.
- **Hosting cost:** [`COST_ANALYSIS.md`](COST_ANALYSIS.md) compares the major blocks by relative operation weights (no prices).
- **One web process only:** it counts each grader key's TMS requests in memory. Graders' keys are also stored encrypted for 7 days, so a restart does not end their conversations.
- **Purge raw personal data after the pilot (SD-26):** `.venv/bin/python -m app.cli purge-raw-pii --before YYYY-MM-DD` counts what would change; add `--apply` to do it. It cannot be undone.

### Driving demo usage

On a fresh deployment, with the demo users seeded and `local/ndr_events.jsonl` present, give the script the platform URL and the platform's two no-reply waits (`NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY`):

```bash
uv run python scripts/demo_usage.py http://127.0.0.1:8000 2m 3m
```

It uses only the public APIs, and the split of the 2,000 NDRs is fixed, so each run does the same: 40% chat with the agent; 30% never reply (reminder, then handover to ops; half of them write to ops once); 30% reply once after the reminder, then go silent (40% of them are worked by a desk user: a new delivery 40%, online payment 20%, a new address 20%, STOP 10%, or the customer ignores the desk user and the chat stays open 10%). It waits as long as the two waits need, writes a report to `local/demo_runs/`, and refuses a platform that has been used already (`--force` overrides). `--limit N` runs only the first N NDRs, in the same shares. The model calls are real and billed. Make the waits longer than the time it takes to chat with everyone (about 35 minutes at the default 16 chats at once, or raise `--concurrency`), or the last of the chatting customers are reminded and handed over before their turn.

### Trying the eval hooks

Set `EVAL_HOOKS_ENABLED=true` in `.env`, restart the app, then:

```bash
curl -s localhost:8000/api/eval/conversations -H 'content-type: application/json' \
  -d '{"awb": "<awb>", "tms_api_key": "<tms key>"}'
curl -s localhost:8000/api/eval/conversations/<id>/messages -H 'content-type: application/json' \
  -d '{"text": "day after tomorrow morning"}'
```

## Environment variables

See [`.env.example`](.env.example).

| Variable | Description |
|----------|-------------|
| `APP_ENV` | `development` (default; serves API docs at `/docs`) or `production` |
| `WEB_HOST`, `WEB_PORT` | Where the web process listens (`127.0.0.1`, `8000`) |
| `LLM_API_KEY` | DeepSeek API key |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `SARVAM_API_KEY` | Only to run another model: the key of its provider |
| `DATABASE_URL` | Database connection string |
| `PII_ENCRYPTION_KEY` | Base64 32-byte key for personal data at rest; generated by `setup.sh` |
| `TMS_BASE_URL`, `TMS_API_KEY` | Our own TMS tenant |
| `RATE_CEILING_P0` to `RATE_CEILING_P3` | Requests per minute allowed up to each priority (27, 20, 12, 8) |
| `LLM_MODEL` | A model integrated in `app/llm/registry.py`: `deepseek-flash` (in use), `claude-haiku-5-5`, `claude-haiku-5-5-medium`, `claude-haiku-5-5-high`, `claude-sonnet-5-6`, `gpt-6-luna` or `sarvam-105b-conversations`. Prices are in `app/llm/pricing/`, in USD |
| `EVAL_HOOKS_ENABLED` | Turns the grader hooks on (`false`) |
| `EVAL_TURN_TIME_LIMIT`, `EVAL_NO_REPLY_DELAY` | Eval turn limit and no-reply wait (`35s`, `5m`) |
| `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY` | Live no-reply waits (`12h` each) |
| `POLL_INTERVAL`, `SWEEP_TARGET_CYCLE` | How often to look for new NDRs, and the shortest time between two full reads of the feed for closures (`60s`, `15m`) |
| `WORKER_CONCURRENCY` | Job slots in the worker (`8`). One is kept for first contacts and no-reply timers; TMS write retries use at most a quarter |
| `FRONTEND_DIST` | Folder of the built web pages (`frontend/dist`) |
| `NDR_SKIP_FRONTEND` | Shell only: `1` stops the scripts building the frontend |
| `POSTGRES_PASSWORD` | Docker Compose only |

## Test logins

Demo-only accounts with fake credentials.

| Role | Username | Password |
|------|----------|----------|
| Customer (web chat) | Any customer phone number from the NDR data (10 digits) | None: sign-in is by phone number only, for the hackathon (SD-16) |
| Desk (ops console) | `demo_desk`, `demo_desk2` … `demo_desk40` (forty) | `demo-desk-only-not-secret` (demo only) |
| Ops lead (ops console) | `demo_lead` | `demo-lead-only-not-secret` (demo only) |

The home page of the frontend lists all of these in a dropdown: the ops lead, the forty desk users and 50 customer phone numbers (the first 50 in the NDR data), with the password shown for each (SD-84). The list is in `frontend/src/shared/demoLogins.ts`.

`python -m app.cli seed-demo-users` creates these accounts, or resets their passwords, in any environment, production included, because the hackathon needs them there (SD-50). The passwords are public, so anyone with the link can sign in: remove the accounts after the hackathon.

## Feature status

| Feature | Status | Notes |
|---------|--------|-------|
| Requirements doc (`PROJECT_REQUIREMENTS.md`) | ✅ | Drafted; needs checking against the original brief |
| M1 Discovery note (`docs/discovery.md`) | ✅ | Cut to the five required sections after first draft ran past 2 pages; remaining open items listed in its §6 |
| Architecture (`ARCHITECTURE.md`) | ✅ | Approved by the project owner on 2026-12-25; on 2026-12-26 the separate high-level design was merged in and module detail moved to the LLD, review of the merged version TBD. Components, invariants, state machines, data model, targets, 10x analysis, trade-offs; open questions in §14 |
| Stakeholder decisions (`STAKEHOLDERS_SIMULATION.md`) | ✅ | SD-01 to SD-65 decided; SD-35, 37–39, 42–45, 47 and 48 accepted as implemented (2026-12-25); SD-27 to SD-29 no longer apply after WhatsApp was dropped (SD-16) |
| Low-level design (`docs/lld/`) | ✅ | Reviewed and approved by the project owner; reconciled with the code on 2026-12-25. Index plus 10 module files: schema and purge, TMS client and limiter, ingestion, jobs, conversation engine, understanding and LLM gateway, domain rules, write-back, customer channels, HTTP API, frontend routes and eval harness; open questions in the index §10 |
| WhatsApp Cloud API onboarding | ⬜ | Dropped by the project owner (2026-12-24): the customer channel is a web chat (SD-16) |
| Development plan (`docs/development/MASTER_PLAN.md`) | ✅ | 13 phases with tests and acceptance criteria, and phase 14, all built; `docs/deviations.md` lists 33 deviations, approved and folded into the architecture and LLD (DEV-010 and DEV-012 superseded by later code) |
| Phase 00: foundation | ✅ | Config, core types, encryption, redacted logging, scripts, Docker files |
| Phase 01: data layer | ✅ | 20 tables, repositories, recorder |
| Phase 02: domain rules and code understanding | ✅ | Dates, address parser, STOP/yes/no/abuse rules, PII masker (code only; other people's names are not masked, T34); no native Hindi or Tamil review; address parser weaker on unseen phrasing |
| Phase 03: TMS client | ✅ | Tested against a fake TMS; the live sandbox was read in phase 09, writes to it are untested |
| Phase 04: LLM gateway | ✅ | DeepSeek Flash in production, Claude Haiku 5.5 at medium effort as the fallback (T33). On 2,000 simulated chats: 97.2% strict pass, 99.0% right outcome, $0.00021 per rescued shipment (`docs/EVAL_REPORT.md`) |
| Phase 05: jobs and write-back | ✅ | Queue, ledger, retries, recovery; tested against a fake TMS only |
| Phase 06: channels and outbound | ✅ | Web chat and eval providers, templates in 4 languages, send gate; wording awaits native-speaker review ([list](docs/wording-review.md)) |
| Phase 07: conversation engine | ✅ | All five reason flows and the general flow, STOP, reminder and handover, desk actions; after a booked re-attempt only a prepaid switch stays with the agent (SD-54); the customer is told when a TMS-side RTO overrides a re-attempt (SD-53); tested with a fake TMS and a scripted model |
| Unfamiliar reasons, the general question, off-topic close, agent scope (SD-58 to SD-64) | ✅ | The agent handles a stored NDR with any reason code or language. Tested with a fake TMS and, on synthetic messages, with the live model. Ingestion stores such NDRs since phase 14 step 1. The new Hindi, Hinglish and Tamil texts await native review |
| Phase 08: web process and eval hooks | ✅ | `/api/eval/*`, health; checked with `curl` against a fake TMS |
| Phase 09: ingestion and worker | ✅ | Polling, baseline, sweep, closure, webhook, worker; live baseline of 2000 sandbox NDRs with no 429 |
| Phase 10: console and chat API | ✅ | Ops login (no lockout, SD-56), conversations, takeover, desk actions (no desk RTO while a re-attempt is pending, SD-53), chat, live updates, metrics with the open-NDR count (SD-55), brands |
| Phase 11: frontend | ✅ | Customer chat and ops console; walked through in Chrome with [screenshots](docs/development/screenshots/); Safari not checked |
| Phase 12: system verification | ✅ | Accuracy harness, fault soak, PII canary and purge; CI passes on GitHub |
| Phase 13: per-model LLM modules, USD costs | ✅ | Each model has its own completion, usage, errors, retry, prompt, limits and pricing modules; costs are USD ranges; target $0.111 per rescue |
| Phase 14: ingestion redesign | ✅ | Every feed record is stored on its own ([phase file](docs/development/phases/phase-14-ingestion-redesign.md)); new NDRs found within a minute or two, closures within about 25 minutes at up to 4,000 open; NDRs missed during downtime are recorded; tested in simulated days with faults and on the live sandbox. |
| Stress-test skill (`.claude/skills/stress-test/`) | 🚧 | Black-box team (lead + ops-lead/desk/customer personas) that attacks one live link over the APIs through a file message board; no spend cap or load ceiling (SD-51), lead is blind too (SD-52); scripts smoke-tested, not yet run end-to-end against the app |
| Fake-TMS stress simulation (`.claude/skills/stress-test-with-fake-tms-simulation/`) | 🚧 | Local only: the app on port 8010 with a fresh `ndr_stress` database against a fake TMS on 8099 that starts with the 2,000 open NDRs, gets up to 16,000 new ones at 500 a minute in batches (from all 2,000 new eval events) and is changed by people at the TMS with our tenant key (SD-77). A scripted crowd plays every customer (60% answer, 40% late or silent), one Sonnet agent plays the hard ones, and ops lead, desk and TMS-operator personas act on it; reminder after 2 minutes and handover after 3 for the run (SD-79). Checked in a 7-minute run without the personas; no full run yet |
| Eval report fixes: special cases (SD-66 to SD-76, SD-78) | 🚧 | Somebody else answering, a death, two fixes in one message, a language request, a parcel already received, a lost parcel in the remark, a reminder after a reply. Tested with scripted readings, not yet measured on a real model; not all apply while an address is being collected (DEV-035) |
| Rate limit for each model provider | ✅ | Calls to a provider with a requests-a-minute limit (Sarvam: 60) wait for a free slot within the turn's time; a 429 with Retry-After is waited out once |
| Deployment on Railway ([`DEPLOYMENT.md`](DEPLOYMENT.md)) | ✅ | Dev and production, each with web, worker and PostgreSQL; deployed with `railway up`; eval hooks on in both (SD-57); health, frontend, demo login and TMS polling checked on 2026-12-26; uptime commitment TBD (Q12) |
| M2 TMS client | ✅ | Retries, backoff, priority rate limiter, pagination, idempotent write-backs, lost-response reconciliation; writes to the live sandbox untested (see Phase 03 and 05) |
| M3 Conversation agent | ✅ | Five reason flows plus a general flow, four languages, confirm-back, one reminder, polite close, STOP; 97.2% strict pass on 2,000 simulated chats ([eval report](docs/EVAL_REPORT.md)) |
| M4 Write-back and timeline | ✅ | Ledger with one key per write; per-shipment event timeline |
| M5 Ops console | ✅ | Live list with filters, conversation view, takeover and handback, metrics |
| M6 Safety | ✅ | PII masked in prompts and logs, guardrail against refund and discount promises, STOP opt-out |
| G1 Eval harness and cost per rescue | ✅ | 300 gold samples and simulated chats; $0.00021 per rescued shipment on the production model |
| G2 Per-brand config | ✅ | Tone, allowed actions and opener languages per brand (SD-22, SD-25) |
| B1 Outbound voice call | ⬜ | Out of scope for now (SD-17) |
| B2 Pincode serviceability check | ✅ | Format check, then the TMS pincode lookup with a per-tenant cache |
| B3 Replies in Hindi and Tamil script | ✅ | Script per language (SD-30); wording awaits native-speaker review |

## AI usage log

One line per activity; details in [`AI_USAGE_LOG.md`](AI_USAGE_LOG.md).

| Date | Tool / Model | Activity | Human–AI Interaction |
|---|---|---|---|
| 2026-12-22 | Claude Code / Sonnet 5.5 | Repo rules and doc skeletons (ACT-001) | AI scaffolded; owner reviewed |
| 2026-12-23 | Claude / TBD for the draft; Sonnet 5.5 for the revision | Project requirements (ACT-002) | AI drafted and revised from human-supplied content and review points |
| 2026-12-23 | Claude Code / Sonnet 5.5 | M1 discovery note (ACT-003) | AI wrote; human set mitigations and reviewed |
| 2026-12-23 | Claude Code / Sonnet 5.5 | pr-create skill (backfilled from git) (ACT-004) | AI co-authored; human direction unknown; human reviewed and approved |
| 2026-12-23 | Claude Code / Opus 5.5 | Architecture draft (ACT-005) | AI wrote from human brief; human approved the document |
| 2026-12-23 | Claude Code / Opus 5.5 | Council review and sandbox experiments (ACT-006) | AI reviewed and experimented; human read every point before deciding |
| 2026-12-24 | Claude Code / Opus 5.5 | Stakeholder decisions log and doc updates (ACT-007) | Human made every decision; AI recorded and applied them |
| 2026-12-24 | Claude Code / Sonnet 5.5 | Polling and rate-limiter design fixes (ACT-008) | Human raised concerns; AI revised; human approved |
| 2026-12-24 | Claude Code / Opus 5.5 | High-level design (ACT-009) | AI wrote; human accepted it |
| 2026-12-24 | Claude Code / Opus 5.5 | HLD refinements and WhatsApp redesign (ACT-010) | Human changed the channel; AI rewrote; human reviewed and approved (WhatsApp later dropped) |
| 2026-12-24 | Claude Code / Sonnet 5.6 | WhatsApp Cloud API onboarding (later dropped) (ACT-011) | AI guided and added config; human role TBD |
| 2026-12-24 | Claude Code / Opus 5.5 | Low-level design and web chat revision (ACT-012) | Human set stack, channel and scripts; AI designed; human reviewed and approved |
| 2026-12-24 | Claude Code / Opus 5.6 | Development plan and deviation log (ACT-013) | Human chose DB; AI checked LLD and planned; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Phases 00–03 built (ACT-014) | Human directed; AI built and tested; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Abuse and callback rules (ACT-015) | Human decided SD-33/34; AI implemented; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Phases 04–06 built (ACT-016) | Human decided SD-32 and approved deviations; AI built; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | STOP opts out only (SD-41) (ACT-017) | Human overrode STOP handling; AI applied it; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Phases 07–08 built (ACT-018) | Human directed; AI built and tested; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Phases 09–10 built (ACT-019) | Human directed; AI built and tested; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Phases 11–12 built (SD-46) (ACT-020) | Human decided SD-46; AI built and tested; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Per-model LLM modules, USD costs (phase 13) (ACT-021) | Human set design rules and approved plan; AI built; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Rename `g1/` to `eval_harness/` (ACT-022) | Human asked and chose the name; AI renamed; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | AI usage log restructure (ACT-023) | Human specified the format; AI migrated; human reviewed and approved |
| 2026-12-24 | Claude Code / Sonnet 5.6 | Rewrite README setup as numbered steps (ACT-024) | Human asked for simpler steps; AI rewrote; human reviewed and approved |
| 2026-12-25 | Claude Code / Sonnet 5.6 | Store graders' keys encrypted to survive restarts (ACT-025) | Human set the need and approved the plan; AI built and tested; human reviewed and approved |
| 2026-12-25 | Claude Code / Sonnet 5.6 | Two setup paths: `setup.sh` and manual (ACT-026) | Human specified the setup, asked for reset flags, reviewed and approved; AI implemented |
| 2026-12-25 | Claude Code / Sonnet 5.6 | Print app links from `server.sh` (ACT-027) | Human asked for the links and reviewed; AI implemented |
| 2026-12-25 | Claude Code / Sonnet 5.6 | API docs at `/docs` in development (ACT-028) | Human asked to enable them for development; AI implemented; human reviewed and approved |
| 2026-12-25 | Claude Code / Sonnet 5.6 | Demo users in production, five desk and one lead (ACT-029) | Human decided (SD-50); AI implemented; human reviewed and approved |
| 2026-12-25 | Claude Code / Opus 4.8 | Stress-test skill: black-box API attack team (ACT-030) | Human specified the design and decided SD-51/52; AI built; human reviewed and approved |
| 2026-12-25 | Claude Code / Opus 5.5 | Reconcile ARCHITECTURE, HLD, LLD and deviations with the code (ACT-031) | Human set code as the source of truth, chose how to treat deviations, SDs and the log; AI reconciled; human reviewed |
| 2026-12-26 | Claude Code / Opus 5.5 | Post-booking rules, desk RTO block, open-NDR count, pincode cache per tenant, no login lockout (ACT-032) | Human decided SD-53 to SD-56, the cache key and the open-NDR count; AI explained, researched PII tools, built and tested; human reviewed |
| 2026-12-26 | Claude Code / Opus 5.6 | Check document boundaries; merge the HLD into ARCHITECTURE.md (ACT-034) | Human set the document hierarchy, chose the merge, corrected the conflict rule and asked for one architecture skill; AI checked, merged and fixed mismatches; human reviewed and approved |
| 2026-12-26 | Claude Code / Opus 5.6 + Haiku | Audit and fix the Claude Code skills, agents and stress-test guard; stress test of the local server (ACT-035) | Human ran the audit, asked to apply all of it, set the stress-test target and team, and asked for the `board.sh` fix; AI audited, fixed, tested and ran the stress test; human reviewed and approved |
| 2026-12-26 | Claude Code / Opus 5.5 | Deploy dev and production on Railway; `DEPLOYMENT.md` (ACT-036) | Human chose the host, env files, eval hooks (SD-57), terminal deploys and private URLs, and ran the setup commands; AI planned, debugged and wrote the docs |
| 2026-12-26 | Claude Code / Opus 5.5 + Opus 5.6 | Hosting cost analysis by block; `COST_ANALYSIS.md` (ACT-037) | Human asked for relative operation weights, no prices and hosting only; AI analysed the code, wrote it, then checked and corrected it; human reviewed |
| 2026-12-27 | Claude Code / Opus 5.6 | NDR ingestion: fault analysis, proposed design and a problem brief for an outside solver (ACT-038) | Human raised the problem, supplied the feed facts and asked for the brief; AI found the faults, simulated designs and wrote it; human reviewed |
| 2026-12-27 | Claude Code / Opus 5.6 | Handling of unfamiliar reasons and languages, and the agent's scope (ACT-039) | Human designed the approach, decided SD-58 to SD-64 and asked for the build with subagents; AI tested the current behaviour, raised gaps, wrote the documents, built and tested it |
| 2026-12-27 | Claude Code / Opus 5.6 | Ingestion redesign: solution review, design, phase 14 plan and build (ACT-040) | Human brought a solution from another AI session, made the TMS the source of truth and asked for a design and a multi-session phase; AI reviewed it with subagents, simulated the final design, wrote the documents, built all four steps and checked them on the live sandbox; human approved phase 14; review of the code TBD |
| 2026-12-27 | Claude Code / Opus 5.6, Haiku | Plan for an eval mode with our own TMS simulation, and a fix for lost house numbers (ACT-041) | Human asked for the mode and its size, chose the plan and the pass mark; AI collected scenarios with subagents, tested unusual chats on the live model and fixed the address parser |
| 2026-12-27 | Claude Code / Opus 5.6, Sonnet | Simulated eval mode with 4,000 NDRs and 1,500 chats (ACT-042) | Human asked for the build and for subagents to write the data, checked the pilot and decided eleven open questions; AI built the mode, had the chats written, played all 1,500 on the live model (1,353 passed) and corrected eleven faults in the tests |
| 2026-12-27 | Claude Code / Opus 5.5 | Stress-test simulation against a fake local TMS (ACT-043) | Human asked for the skill, its actors, all 2,000 new events, a batch API, 16,000 NDRs at 500 a minute, a 60% answer rate with one Sonnet customer agent and short waits, and decided SD-77 and SD-78; AI built it and checked it in short runs; full run and review TBD |
| 2026-12-27 | Claude Code / Opus 5.6, Sonnet 5.6 | More LLM models and 500 cases for comparing them (ACT-044) | Human chose the models and provided the keys; AI researched them, built the model modules and the cases, checked each real API once except OpenAI's; review TBD |
| 2026-12-27 | Claude Code / Sonnet 5.6 | The fixes recommended by the eval report, including SD-66 to SD-78 (ACT-045) | Human asked for the fixes; AI built and tested them without calling a real model; review TBD |
| 2026-12-27 | Claude Code / Opus 5.5, Sonnet 5.5 | Comparing DeepSeek, Haiku and Sarvam, and the first fixes from it (ACT-046) | Human asked for the comparison and the fixes; AI compared the runs, and three subagents built the fixes without calling a real model; review TBD |
| 2026-12-27 | Claude Code / Opus 5.5, Sonnet 5.5 | The rerun of three models, the rate limiter fixed, prompt understand_v5 (ACT-047) | Human ran the models; AI compared them, fixed the limiter and the prompt without calling a model; review TBD |
| 2026-12-27 | Claude Code / Sonnet 5.5 | Demo usage script and forty demo desk users (ACT-048) | Human set the split and the inputs; AI wrote and tried the script; human review TBD |
| 2026-12-27 | Claude Code / Sonnet 5.5 | Final doc cleanup (ACT-049) | Human asked for the fixes and the branch; AI edited the README and requirements checklist; human review TBD |
| 2026-12-27 | Claude Code / Opus 5.5 | PII tool bake-off and masker pattern fixes (ACT-050) | Human chose code-only masking for cost; AI ran the tests with subagents, wrote the patterns and docs; human review TBD |
| 2026-12-27 | Claude Code / Opus 5.5, Sonnet 5.5 | First full fake-TMS stress run, and fixes to the simulation skill (ACT-051) | Human chose the run settings and asked for the fixes; AI ran the run and fixed the skill; human review TBD |
| 2026-12-27 | Claude Code / Sonnet 5.5 | Show who is answering in the customer chat (ACT-052) | Human reported the bug and asked for the fix; AI changed code and docs; wording is open (SD-82) |
| 2026-12-27 | Claude Code / Opus 5.5 | Worker lanes and the `jobs_backlog` alert, after the stress run (ACT-053) | Human asked for the low-risk, high-impact fixes; AI chose them, wrote and tested them; human review TBD |
