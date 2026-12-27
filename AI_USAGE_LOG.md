# AI usage log

Detailed record of AI-assisted work, one entry per logical activity, oldest first. The rules are in `.claude/rules/ai-usage-log.md`; the summary table is in `README.md`.

Entries up to ACT-022 were migrated on 2026-12-24 from the earlier README table, which stays available in git history. PRs named under Artifacts were merged by the owner's account; no GitHub review was recorded on any of them, so a merge is not counted as approval.

## ACT-001: Repository rules and documentation skeletons

- **Date:** 2026-12-22
- **Tool:** Claude Code
- **Model:** Sonnet 5.5
- **Activity Type:** Generation | Documentation

### AI Execution

- Scaffolded `CLAUDE.md`, `.gitignore`, `.env.example`, README and ARCHITECTURE skeletons
- Later the same day changed the AI usage log fields to Date, Tool, Used for, What I did myself, Human review (commit `7e8c25d`)

### Human Decisions

- Own contribution: TBD

### Human Review

- **Reviewed:** Recorded as "Reviewed by repo owner". The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: a review is recorded, an approval is not.

## ACT-002: Project requirements

- **Date:** 2026-12-23
- **Tool:** Claude, then Claude Code
- **Model:** TBD for the draft; Sonnet 5.5 for the revision
- **Activity Type:** Generation | Modification

### Human Direction

- Extracted the hackathon website content and supplied it as input
- Wrote the review points; was to define the cost-metric inputs and "rescued" criteria

### AI Execution

- Drafted `PROJECT_REQUIREMENTS.md` (requirements, API spec, checklist) from the hackathon content
- Applied the review feedback to it
- Artifacts: PR #1

### Human Decisions

- Removed informal wording and hackathon dates and repo rules from the main body
- Required names to live in one stakeholder table
- Supplied the cost-metric definitions
- Had hackathon-only requirements moved into a separate section (§10)

### Human Review

- **Reviewed:** `PROJECT_REQUIREMENTS.md` draft, by Yuvraj Singh. The project owner reviewed all of this work (stated 2026-12-25).
- **Feedback:** The changes under Human Decisions
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: reviewed; no explicit approval recorded. README feature status also notes it needs checking against the original brief.

## ACT-003: M1 discovery note

- **Date:** 2026-12-23
- **Tool:** Claude Code
- **Model:** Sonnet 5.5
- **Activity Type:** Generation | Modification

### Human Direction

- Specified two risk mitigations: SLA-aware prioritisation and prompt/query caching

### AI Execution

- Wrote `docs/discovery.md` (users, process, metrics, scope, risks) from `PROJECT_REQUIREMENTS.md`
- First draft exceeded 2 pages and was cut to these sections on review
- Revised the two risk mitigations
- Artifacts: PR #1

### AI Decisions / Recommendations

- Left the "rescued" definition and cost inputs as TBD rather than inventing them ("rescued" since decided in SD-01)

### Human Review

- **Reviewed:** `docs/discovery.md`, including the revised mitigations, by Yuvraj Singh. The project owner reviewed all of this work (stated 2026-12-25).
- **Feedback:** Cut the draft to the required sections
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: reviewed; no explicit approval recorded.

## ACT-004: pr-create skill

- **Date:** 2026-12-23
- **Tool:** Claude Code
- **Model:** Sonnet 5.5
- **Activity Type:** Generation

### AI Execution

- Added the `pr-create` skill (`.claude/skills/pr-create/`), commit `e49bd58`
- Added to this log during the 2026-12-24 restructure; the evidence is the commit and its co-author line
- Artifacts: PR #1

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-005: Architecture draft

- **Date:** 2026-12-23
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Generation

### Human Direction

- Supplied the brief and the scope rules for the document

### AI Execution

- Wrote `ARCHITECTURE.md` from `PROJECT_REQUIREMENTS.md` and `docs/discovery.md`: components, Mermaid diagrams, workflows, data model, integrations, security, reliability, deployment, recommended stack, trade-offs, assumptions, open questions
- Artifacts: PR #2

### AI Decisions / Recommendations

- The tech stack (§11) was a recommendation; unknowns were left as open questions

### Human Decisions

- Decided each council review point (ACT-007)

### Human Review

- **Reviewed:** The document, by Yuvraj Singh, through the council review (ACT-006); re-read the updated document on 2026-12-24
- **Approval:** Approved (document, 2026-12-24). The stack was still awaiting sign-off then; the README later records Python + FastAPI, DeepSeek or Gemini as chosen by the project owner

## ACT-006: Council review and sandbox experiments

- **Date:** 2026-12-23
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Review | Experimentation | Research

### Human Direction

- Asked for the experiments and the crawl; supplied `ndr_events.jsonl` and `sample_conversations.jsonl`

### AI Execution

- Ran a council review of the requirements and architecture
- Ran sandbox experiments: write semantics, validation, feed and rate limit, lost responses, a full shipment crawl, post-write tests
- Analysed the sample data files
- Artifacts: PR #2

### AI Decisions / Recommendations

- Review points, each with its evidence (decided in ACT-007)

### Human Review

- **Reviewed:** Yuvraj Singh read every review point with its evidence before deciding (ACT-007). The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: points were decided in ACT-007; no approval of the review as a whole is recorded.

## ACT-007: Stakeholder decisions applied to requirements and architecture

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Documentation | Modification

### Human Direction

- Made every decision listed under Human Decisions

### AI Execution

- Added the stakeholder-decision rule to `CLAUDE.md`
- Wrote `STAKEHOLDERS_SIMULATION.md`
- Applied the decisions to `PROJECT_REQUIREMENTS.md` and `ARCHITECTURE.md`
- Artifacts: PR #2

### AI Decisions / Recommendations

- Made four proposals, later decided by the owner
- Proposed a glossary and pincode-based opening language (both rejected)

### Human Decisions

- Rescued definition, refusal flow, PII placeholders, 30-minute scope, STOP → RTO (later replaced, SD-41), prepaid handling, no slot change, Telegram channel (later changed, SD-16), bonus scope, architecture fixes
- Rejected the glossary and the pincode-based opening language; kept B1 as future scope
- Set the no-reply waits (reminder after 12 h, handover 12 h later, configurable, 5 min in eval)
- Ruled out writes after RTO, but allowed the opt-out write (SD-20)
- Confirmed keeping the grader key in memory for the life of the conversation

### Human Review

- **Reviewed:** The review points and proposals
- **Approval:** Approved (the decisions listed)

## ACT-008: Architecture fixes for polling and rate limiting

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.5
- **Activity Type:** Modification

### Human Direction

- Raised two concerns: (1) incremental polling assumes new NDRs always have higher IDs; (2) the token bucket is in memory

### AI Execution

- Made the `ndr_id` cursor an optimisation backed by a count check, an order check and a rolling background sweep (`ARCHITECTURE.md` §6)
- Moved the own-key rate limiter from process memory to PostgreSQL with a shared `Retry-After` block and a single-poller lock (§3, §8, §12)
- Added Q15

### Human Decisions

- Approved the fixes

### Human Review

- **Reviewed:** The fixes, re-read by Yuvraj Singh
- **Approval:** Approved (2026-12-24)

## ACT-009: High-level design

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Generation

### Human Direction

- Ran the `/hld` skill; chose the inputs and the output folder

### AI Execution

- Wrote `docs/hld/HLD.md` from `PROJECT_REQUIREMENTS.md` and `ARCHITECTURE.md`: component and process design, conversation and write state machines, data flows, eval/console/Telegram/TMS/LLM contracts, rate-limit and latency budgets, 10x analysis, trade-offs with alternatives
- Artifacts: PR #3

### AI Decisions / Recommendations

- Proposed SD-21 to SD-26 in `STAKEHOLDERS_SIMULATION.md` and refinements to `ARCHITECTURE.md` (HLD §8)

### Human Decisions

- Accepted the HLD and its refinements, and the SD-21 to SD-26 recommendations except the Telegram part (recorded in ACT-010)

### Human Review

- **Reviewed:** The HLD and its proposals, by Yuvraj Singh
- **Approval:** Approved (HLD and refinements; SD-21 to SD-26 except the Telegram part). The later WhatsApp parts are covered by ACT-010

## ACT-010: HLD refinements and WhatsApp channel redesign

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Modification

### Human Direction

- Accepted the HLD and its refinements
- Changed the channel to WhatsApp (SD-16)

### AI Execution

- Applied refinements R1–R8 to `ARCHITECTURE.md`
- Recorded SD-21 to SD-26 as decided
- Rewrote the channel design for WhatsApp Cloud API across `ARCHITECTURE.md`, `docs/hld/HLD.md`, `PROJECT_REQUIREMENTS.md` and `docs/discovery.md`
- Artifacts: PR #3

### AI Decisions / Recommendations

- Proposed SD-27 and SD-28; moved the unanswered template and undeliverable-opener parts of SD-27 to SD-29 (proposed)

### Human Decisions

- Decided SD-27 (opt-in assumed at checkout) and SD-28 (allow-list, with their own number kept in `.env`)
- WhatsApp was later dropped (ACT-012), so SD-27 to SD-29 no longer apply

### Human Review

- **Reviewed:** SD-27 and SD-28. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: the WhatsApp design: templates, 24-hour window, demo allow-list, webhook contract; superseded by ACT-012.

## ACT-011: WhatsApp Cloud API onboarding

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Documentation

### Human Direction

- TBD

### AI Execution

- Added the WhatsApp variables to `.env.example` and described all variables in the README
- Guided the Cloud API onboarding
- The variables were removed again in ACT-012

### Human Decisions

- Own contribution: TBD
- Later dropped WhatsApp (SD-16, ACT-012)

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-012: Low-level design

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Generation | Modification | Research

### Human Direction

- Ran the `/lld` skill; chose Python + FastAPI, one file per module and the backend scope
- Asked for a swappable channel provider (WhatsApp now, Telegram or a chat link later)
- Then dropped WhatsApp for a WhatsApp-style web chat in the same frontend as the console, with sign-in by phone number only

### AI Execution

- Wrote `docs/lld/`: PostgreSQL DDL, Python signatures, algorithms, error tables and test plans for every backend module and the console API
- Made the customer channel a provider-neutral port; marked the §11 stack as chosen and added the port to `ARCHITECTURE.md`
- Revision: rewrote the channel as a web chat (09) and the HTTP API with customer chat and frontend routes (10), replaced the LLM adapter with DeepSeek and Gemini after checking their docs (06), stored message text unencrypted (01)
- Updated `ARCHITECTURE.md`, `STAKEHOLDERS_SIMULATION.md` (SD-16 changed; SD-23 note; SD-27 to SD-29 no longer apply), the HLD status note, `PROJECT_REQUIREMENTS.md`, `docs/discovery.md`, the README and `.env.example` (WhatsApp variables removed)
- Artifacts: PR #4

### AI Decisions / Recommendations

- Proposed SD-30 and SD-31
- Filled HLD gaps (LLD README §9, D1–D11), which need the owner's review

### Human Decisions

- Decided SD-30 (each language in its own script, Hinglish in Latin script) and SD-31
- Chose DeepSeek flash or Gemini
- Ruled out encrypting message text

### Human Review

- **Reviewed:** SD-30 and SD-31 (decided). The LLD itself was reviewed too. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-013: Development plan and deviation log

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Opus 5.6
- **Activity Type:** Generation | Verification

### Human Direction

- Ran the `/engineering-executor` skill; chose PostgreSQL 18 and supplied the DeepSeek key in `.env`

### AI Execution

- Checked the LLD against the requirements, gold samples, sandbox logs and the live DeepSeek API
- Wrote `docs/development/` and `docs/deviations.md`
- Artifacts: PR #5

### AI Decisions / Recommendations

- Proposed SD-32 (decided in ACT-016)

### Human Decisions

- Approved DEV-001 (PostgreSQL 18); approved phases 00–03 to be built

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: the plan as a whole; phases 00–03 were approved for building.

## ACT-014: Phases 00–03: foundation, data layer, domain rules, TMS client

- **Date:** 2026-12-24
- **Tool:** Claude Code, with parallel subagents
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Verification

### Human Direction

- Asked for phases 0–3 to be executed with subagents

### AI Execution

- Built phases 00–03 with unit and integration tests
- Updated `.env.example` and the README
- Artifacts: PR #6

### AI Decisions / Recommendations

- Added DEV-015 to DEV-019 (proposed)
- Proposed SD-33 and SD-34 (decided in ACT-015)

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-015: Abuse and callback rules (SD-33, SD-34)

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation

### Human Direction

- Decided SD-33 and SD-34

### AI Execution

- Recorded both decisions
- Added the rule that sends "don't message me, call me" to the desk, with tests and design doc updates
- Artifacts: PR #6

### Human Decisions

- SD-33: clear insults only
- SD-34: route to ops

### Human Review

- **Reviewed:** The two questions. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: implementation; SD-33 and SD-34 are decided.

## ACT-016: Phases 04–06: LLM gateway, write-back, channels

- **Date:** 2026-12-24
- **Tool:** Claude Code, with parallel subagents
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Verification

### Human Direction

- Asked for phases 4–6 with subagents

### AI Execution

- Built the LLM gateway, jobs and write-back, channels and outbound (customer wording in 4 languages), with tests
- Artifacts: PR #7

### AI Decisions / Recommendations

- Added DEV-020 to DEV-022 (proposed)
- Proposed SD-35 to SD-40

### Human Decisions

- Decided SD-32
- Approved DEV-007, DEV-008 and DEV-011

### Human Review

- **Reviewed:** The items decided or approved above. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: phases 04–06 and the customer wording.

## ACT-017: STOP opts out only (SD-41)

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Modification

### Human Direction

- STOP means opt out and nothing else; it does not return the shipment (the gold eval cases record this)

### AI Execution

- Recorded SD-41 and applied it to the requirements, design docs and two code files
- Artifacts: PR #7

### AI Decisions / Recommendations

- Had treated STOP as also leading to a return to origin (SD-08, SD-21)

### Human Decisions

- Decided SD-41, replacing SD-08 and SD-21; SD-40 closed

### Human Review

- **Reviewed:** The STOP behaviour. The project owner reviewed all of this work (stated 2026-12-25).
- **Feedback:** Overrode the earlier STOP → RTO handling
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: implementation; SD-41 is decided.

## ACT-018: Phases 07–08: conversation engine and eval hooks

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Verification

### Human Direction

- Asked for phases 7 and 8

### AI Execution

- Built the conversation engine, web process and eval hooks with unit and integration tests and a `curl` run against the server
- Artifacts: PR #8

### AI Decisions / Recommendations

- Added DEV-023 and DEV-024 (proposed)
- Proposed SD-42 and SD-43

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-019: Phases 09–10: ingestion, worker, console and chat APIs

- **Date:** 2026-12-24
- **Tool:** Claude Code, with parallel subagents
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Verification

### Human Direction

- Asked for phases 9 and 10 with subagents
- Freed disk space after it filled up

### AI Execution

- Built ingestion, worker, console, chat, SSE and metrics APIs with unit, integration and end-to-end tests
- Ran web and worker against the dev sandbox
- Artifacts: PR #9

### AI Decisions / Recommendations

- Added DEV-025 to DEV-027 (proposed)
- Proposed SD-44 and SD-45

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-020: Phases 11–12: frontend and system verification

- **Date:** 2026-12-24
- **Tool:** Claude Code, with parallel subagents
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Verification | Experimentation

### Human Direction

- Asked for phases 11 and 12 with subagents

### AI Execution

- Built the React frontend and its serving, CI workflow, accuracy harness with two agent fixes, fault soak, PII canary and `purge-raw-pii`
- Ran a browser walkthrough and a 50-conversation live DeepSeek sample
- Artifacts: PR #10

### AI Decisions / Recommendations

- Added DEV-028 to DEV-030 (proposed)
- Proposed SD-46 to SD-48

### Human Decisions

- Decided SD-46: send the pending booking first, then the opt-out

### Human Review

- **Reviewed:** The SD-46 question. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: phases 11–12; SD-46 is decided.

## ACT-021: Per-model LLM modules and USD costs (phase 13)

- **Date:** 2026-12-24
- **Tool:** Claude Code, with subagents for the research
- **Model:** Sonnet 5.6
- **Activity Type:** Research | Implementation | Refactoring | Verification

### Human Direction

- Asked to research DeepSeek pricing, rate limits, concurrency and whether cost is returned by the API
- Set the design rules: one module per LLM feature per model behind the same interface, costs in USD only, varying prices as ranges
- Set the target at ₹10 per rescue converted at 1 USD = 90 INR

### AI Execution

- Researched DeepSeek pricing and limits
- Built per-model modules in `app/llm/`, USD cost ranges, migration `0002`, removal of Gemini
- Updated the requirements and design docs
- Artifacts: PR #11

### AI Decisions / Recommendations

- Proposed the module design and development plan
- Added DEV-031 and SD-49

### Human Decisions

- Approved the plan
- Decided SD-49; rejected SD-36 (rupee prices)

### Human Review

- **Reviewed:** The plan. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25). Earlier note: the implementation; the plan was approved.

## ACT-022: Rename the accuracy harness folder

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Refactoring

### Human Direction

- Asked for a name that does not come from a requirement number

### AI Execution

- Renamed `g1/` to `eval_harness/` and `scripts/g1.sh` to `scripts/eval-harness.sh`
- Artifacts: PR #12

### AI Decisions / Recommendations

- Suggested the name `eval_harness`

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-023: Restructure the AI usage documentation

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Documentation | Refactoring

### Human Direction

- Asked for a one-line README table plus this detailed log, a migration of all history, a `CLAUDE.md` rule that does not bloat it, and no changes to application code or unrelated docs
- Asked to keep the `CLAUDE.md` section concise, relying on the existing entries for the pattern
- Required a check, for any new work, whether it updates an existing entry or needs a new one

### AI Execution

- Migrated the README table into this log, replaced the table, updated `CLAUDE.md`
- Checked that SD, DEV and file references from the old table are present
- Artifacts: PR #13

### AI Decisions / Recommendations

- Merged the two rows each for requirements, discovery note and low-level design
- Backfilled ACT-004 from git

### Human Decisions

- Confirmed "Dellivery" is the correct spelling and "Delhivery" was wrong

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Feedback:** `CLAUDE.md` section too long; add the update-or-new check
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-024: Rewrite the README setup section

- **Date:** 2026-12-24
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Documentation

### Human Direction

- Asked for the setup section to be rewritten to be simpler to follow, as step 1, step 2 and so on

### AI Execution

- Rewrote Setup as seven numbered steps, checked against `.env.example` and the scripts
- Moved the test commands and other notes into new "Tests" and "More details" sections
- Artifacts: PR #14

### AI Decisions / Recommendations

- Kept all earlier information, outside the numbered steps

### Human Decisions

- TBD

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-025: Keep graders' keys across restarts

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Testing | Documentation

### Human Direction

- Proposed storing the key and conversation id in the database, said restarts are expected during grading, and approved the plan

### AI Execution

- Added migration `0003_eval_key.sql`, `EvalKeyRepo`, load and save in the eval API, expiry sweep, tests and docs (DEV-032)
- Integration tests: 139 passed, 2 failed (`test_end_to_end`, `test_pii_canary`); both also fail on the untouched commit
- Asked to fix them on the branch: both named a date that is a Sunday when run on a Friday; the tests now pick a bookable day, and all 141 integration tests pass (run on a Friday)
- Unit and frontend tests passed
- Artifacts: PR #14

### AI Decisions / Recommendations

- Encrypt the key, leave out the AWB, keep request counting in memory

### Human Decisions

- Chose to store the key
- Raised the key lifetime from 24 hours to 7 days

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-026: Two setup paths, setup.sh and manual

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Testing | Documentation

### Human Direction

- Asked for two setup paths, `setup.sh` and manual, with the script an exact mirror of the manual one
- Asked for prerequisites to be checked and installed only if missing, for the script to ask for the keys in the terminal, for the "run the setup script" step and Docker steps to be removed

### AI Execution

- `setup.sh` now checks and installs prerequisites and asks for unset keys (`env_setup.py --ask`); Intel Mac PostgreSQL path added to `common.sh`
- Rewrote README Setup with the two paths, removed the Docker note, added a unit test
- Artifacts: PR #15

### AI Decisions / Recommendations

- Replaced the removed step with the manual database, data and frontend commands, so manual setup is complete
- Kept the Docker files and `POSTGRES_PASSWORD`, which were not setup steps

### Human Decisions

- The setup design above

### Human Review

- **Reviewed:** Tests section and the other unchanged parts of the README; the two setup paths ("review done") and the reset flags
- **Approval:** Approved ("reviewed and approved")

### Follow-up: keep by default, reset by flag

- Human asked whether a rerun keeps the previous setup, then for keep-by-default and flags to recreate the database, packages and env
- AI added `--fresh-db`, `--fresh-packages` and `--fresh-env`, with tests and README
- AI decisions: confirm before deleting; keep `PII_ENCRYPTION_KEY` when the database is kept; packages means project packages, not system tools

## ACT-027: Print app links from server.sh

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Documentation

### Human Direction

- Asked for links to the customer chat, ops console and API from `scripts/server.sh start`

### AI Execution

- `server.sh` prints the three addresses on `start`, `restart` and `status` while the web process runs; README updated

### AI Decisions / Recommendations

- Read host and port from the app settings so `.env` is honoured
- The API line shows the `/api` base and `/healthz`; the API docs pages stay disabled

### Human Decisions

- TBD

### Human Review

- **Reviewed:** Human reported the review done ("review done"). The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

---

## ACT-028: API docs in development

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Testing | Documentation

### Human Direction

- Asked how to see Swagger-style API docs, then asked to enable them for `APP_ENV=development`

### AI Execution

- `/docs` and `/openapi.json` served in development only, with endpoints grouped by tag; `server.sh` prints the link; unit test, README and ARCHITECTURE updated

### AI Decisions / Recommendations

- `create_app` keeps the docs off unless asked; ReDoc stays off
- Flagged that `APP_ENV` defaults to `development` and the Docker files do not set it

### Human Decisions

- Enable the API docs when `APP_ENV=development`
- Group the endpoints by area in the docs

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

---

## ACT-029: Demo users in production

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Sonnet 5.6
- **Activity Type:** Implementation | Testing | Documentation

### Human Direction

- Seed demo users even in production: five desk users and one ops lead

### AI Execution

- Removed the production refusal from `seed-demo-users`, added four desk users, updated the tests and docs, recorded SD-50

### AI Decisions / Recommendations

- Kept `demo_desk` and added `demo_desk2` to `demo_desk5`, sharing the desk demo password
- Flagged that the public passwords let anyone with the link sign in

### Human Decisions

- Demo users are seeded in production (SD-50)

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-030: Stress-test skill (black-box API attack team)

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Opus 4.8

- **Activity Type:** Design | Implementation

### Human Direction

- Design a stress-test system that takes one live link and tries to break it: a reasoning-model lead directing three cheap subagent personas (ops lead, ops desk, customer), coordinating through a shared message board, acting as users over the APIs only, knowing nothing of the code
- Customer phone numbers are discovered on the fly; each new unique number is a new customer
- No spend cap and no load ceiling (SD-51); the lead is black-box too (SD-52)

### AI Execution

- Built `.claude/skills/stress-test/`: `SKILL.md` (lead playbook: preflight, waves, authz matrix, coordinated races, compile), `bin/api.sh` (sole egress; per-agent cookie jar, Origin header, traffic log, single-target + kill-switch invariants, no throttle), `bin/board.sh` (file-per-message board: post/read/wait), `bin/guard.sh` (PreToolUse backstop keeping personas in the run dir, off git/grep/agent), and templates
- Added three agent briefs in `.claude/agents/` (Haiku, capped turns, tools limited to Bash/Read/Write)
- Gitignored `.stress-test/`; recorded SD-51 and SD-52; smoke-tested board and guard on macOS

### AI Decisions / Recommendations

- Kept two non-throttle guardrails despite "no caps": one authorized target and a hard kill switch, since they bound what is tested and let the owner stop a run
- Recommended running the skill from a fresh session so the lead starts with no repo context

### Human Decisions

- No spend cap, no load ceiling (SD-51); lead is black-box like an outsider (SD-52)

### Human Review

- **Reviewed:** Yes. The project owner reviewed all of this work (stated 2026-12-25).
- **Approval:** Approved by the project owner (2026-12-25).

## ACT-031: Reconcile ARCHITECTURE.md, HLD, LLD and deviations with the code

- **Date:** 2026-12-25
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Documentation | Review

### Human Direction

- A trace review (`.trace/runs/2026-12-25_211822/`) found the design documents had drifted from the code
- Treat the current code (`app/`, `frontend/`, `eval_harness/`, `tests/`) as the source of truth; reconcile ARCHITECTURE.md, the HLD and every LLD with it; leave `PROJECT_REQUIREMENTS.md` alone
- Remove TBD everywhere except in open-question sections; mark the HLD and LLD reviewed and approved; questions about how things could be done differently go in the open questions
- The owner has reviewed all earlier work, so every "review pending" in the AI usage log is wrong
- Update `docs/deviations.md` after the reconciliation

### AI Execution

- Read each LLD against its modules and rewrote it to match the code: LLD 01 (repository signatures, row models in `core/records.py`, `ON CONFLICT DO NOTHING`, decrypt-failure handling, PostgreSQL 18, a new §3.6 on the raw PII purge), 02 (snapshot model, wait rule, request checks), 03 (full rewrite: the poller has no queue, checks on sweep pages, no `brand` in `NDR_INGESTED`), 04 (full rewrite: job table, handlers, recovery, maintenance order), 05 (full rewrite from `decide.py` and `turn_service.py`), 06 (STOP phrases in every flow, masking of 5+ digit runs, error mapping, prompt), 07, 08 (L3 re-check before send, settle, recovery), 09 (locking gate transaction, `on_sent`, catalogue checks), 10 (full rewrite, plus the eval harness as §3.10), and the index (layout, import rules, logging, configuration, open questions)
- Rewrote the HLD without the WhatsApp parts: web chat contracts, code-accurate invariants, flows, API, alerts, configuration and open questions
- Updated ARCHITECTURE.md: status, data model, integration notes, CI and deployment, stack, the ledger and reply trade-offs, open questions Q1 and Q13 answered
- Marked SD-35, 37, 38, 39, 42, 43, 44, 45, 47 and 48 Decided as built, and added SD-50 to SD-52 to the index
- Marked every deviation Approved with a "Resolved in" line; DEV-010 and DEV-012 Superseded, because the code changed after them
- Replaced the pending reviews and approvals in this log and the README table; removed TBD from `docs/discovery.md` outside its open questions
- Artifacts: `ARCHITECTURE.md`, `docs/hld/HLD.md`, `docs/lld/*.md`, `docs/deviations.md`, `STAKEHOLDERS_SIMULATION.md`, `docs/discovery.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Found two deviations the code no longer has: cookies are `Secure` in every environment (DEV-010), and `NEW` chat threads are listed (DEV-012)
- Kept `Model: TBD` and `Own contribution: TBD` in earlier entries, because CLAUDE.md forbids inventing them
- New open questions raised from the code: ids under a changed NDR prefix (ingestion-1), closed conversations' NDRs left open (ingestion-2), one pincode cache for every tenant (domain-1), the login limit behind a proxy (api-1)

### Human Decisions

- Deviations: approve every entry and mark it resolved, keeping the history
- Proposed SDs: mark them Decided as built
- AI log: every pending or TBD review becomes reviewed, and every pending approval becomes approved
- TBD removal scope: the design documents and `docs/discovery.md`

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-26)
- **Approval:** TBD

## ACT-032: Open questions from ACT-031 decided and built (SD-53 to SD-56, pincode cache per tenant)

- **Date:** 2026-12-26
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Generation | Documentation | Research

### Human Direction

- Asked for plain explanations, with examples, of the notes raised in ACT-031 (`NDR_INGESTED` without brand, the 5+ digit masking rule, the unreadable draft, the after-RTO re-check, ingestion-1, ingestion-2, domain-1, api-1, HK-04)
- Asked to look online for open-source tools that detect PII in free text; masking is to be discussed again
- Polling (ingestion-1) is to be discussed later; nothing changed there

### AI Execution

- Explained each point from the code, with worked examples; traced the full masking path from the inbound message to the LLM's structured answer
- Searched the web for open-source PII detectors (Presidio, GLiNER-based models, Indian-language models and libraries) and summarised them for the masking discussion; no code changed for masking
- Ledger rule L6: a desk RTO is refused with `REATTEMPT_PENDING` while a re-attempt of the shipment is pending or sent (`app/writeback/ledger.py`, `app/core/writes.py`, `app/writeback/executor.py`)
- New template `rto_override` in 4 languages; sent when a re-attempt is rejected or refused with `AFTER_RTO` (`app/conversation/decide.py`, `app/outbound/`, `docs/wording-review.md`)
- After a booked re-attempt, the agent still makes a confirmed prepaid switch and keeps `rescued_reattempt`; every other request gets `booking_stands` and goes to ops (`_after_booking`, `_prepaid_after_booking`; rules read the confirm answer as `CONFIRMING`)
- Every conversation close except `closed_in_tms` sets `ndr_event.handled_by_us`; `tms_status` is untouched
- Migration `0004_pincode_cache_tenant.sql`: the pincode cache is keyed by tenant and pincode; `check_pincode` takes `tenant_ref`
- Removed the ops login failure counter and `TOO_MANY_ATTEMPTS`
- Metrics: `open_ndrs` in `GET /api/metrics` and a row "Open NDRs now, not handled by us" on the console metrics page (`app/db/repos/metrics.py`, `app/api/metrics.py`, `frontend/src/console/MetricsPage.tsx`, `frontend/src/shared/types.ts`), with an integration test
- Tests: unit tests for L6, the after-booking rules, `rto_override` and the per-tenant cache; integration tests for a desk RTO waiting on a pending re-attempt and for booking then prepaid then a change request; updated the lockout, migration-number and cache tests. `scripts/test-unit.sh` and `scripts/test-integration.sh` pass
- Recorded SD-53 to SD-56; updated ARCHITECTURE.md (§3, §4.4, §5.1, §7, §12, A7), HLD (interrupt 6, login, desk actions), LLD 01, 03, 05, 07, 08, 09, 10 and the LLD index open questions (ingestion-2, domain-1 and api-1 closed)
- Artifacts: the files above, `STAKEHOLDERS_SIMULATION.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Recommended blocking desk RTO while a re-attempt is pending or booked, and a message when a TMS-side RTO overrides a booking; the owner narrowed the block to pending only
- Recommended `handled_by_us` over setting `tms_status = closed`, because the count check compares our open count with the TMS feed
- Also sent `rto_override` when a re-attempt is refused with `AFTER_RTO` at request time, not only when a queued one is rejected, because the customer had just confirmed a delivery in both cases
- A prepaid switch after a booking keeps the outcome `rescued_reattempt`, and one that does not go through goes to ops without changing the outcome
- Limit recorded in SD-53: shipment status is read only when we write, so an RTO from the TMS side after a booking was confirmed is not seen
- Found that the dashboard had no open-NDR count; the owner then asked for one
- Counted open NDRs now rather than over the date window, because "open" is a present state; the brand and channel filters still apply

### Human Decisions

- SD-53: block a desk RTO while a re-attempt write is pending; allow it once booked; tell the customer when an RTO from the TMS side overrides a booking, with the wording given
- SD-54: after a re-attempt only the prepaid switch stays with the agent; address changes and everything else go to ops
- SD-55: keep `tms_status` as a mirror of the TMS, set `handled_by_us` on every close, count open NDRs as open and not handled by us
- SD-56: no login lockout and no other login security
- domain-1: add `tenant_ref` to the pincode cache with a migration
- `NDR_INGESTED` does not need the brand: it is one join away
- Add the open-NDR count (open and not handled by us) to the dashboard
- Asked for a commit and a PR

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-26)
- **Approval:** TBD

## ACT-034: Document boundaries, and the HLD merged into the architecture

- **Date:** 2026-12-26
- **Tool:** Claude Code
- **Model:** Opus 5.6
- **Activity Type:** Review | Documentation

### Human Direction

- Stated the rule: each lower document expands the higher one in detail and does not repeat its decisions; if the LLD differs from a higher document, the higher document is updated
- Asked for a check that requirements, architecture, HLD and LLD each stay within their boundary, and whether architecture and HLD should become one `ARCHITECTURE.md`
- After the findings, asked for the fix, with the size of the architecture document kept within its purpose
- Pointed out that most fixes start in the code or LLD, so "the higher document always wins" would work against the latest fixes; suggested a rule in `CLAUDE.md` to check the higher levels before a low-level change
- Asked to delete the `hld` skill and keep one architecture skill
- Supplied the guidance on keeping `CLAUDE.md` short, structured and consistent, with path-scoped rules for file-specific instructions

### AI Execution

- Read the documents and checked suspected mismatches against the code
- Rewrote `ARCHITECTURE.md` with the architecture-level content of both documents (about 6,300 words, from about 22,600 in the two) and deleted `docs/hld/HLD.md`; section numbers 1 to 14 are unchanged
- Moved detail to the LLD: rate-limit classes and TMS call behaviour (02), alert kinds (01), first-contact and eval-turn budgets (03, 05), the environment variables and module-level trade-offs (LLD README §6, §8)
- Fixed mismatches: ledger rule L6 and three state changes missing from the higher document, the LLM time limit, a removed login lockout, old interrupt numbers, and a claim that masked message text goes on the timeline
- Requirements: added decided rules that were only in lower documents (SD-07, SD-13 to SD-15, SD-30, SD-34, SD-42, SD-43, SD-46, SD-53, SD-54), removed design solutions, updated the cost notes (SD-49)
- Updated references in code comments (no behaviour change), `STAKEHOLDERS_SIMULATION.md`, `docs/deviations.md`, the development plan, the `lld` and `engineering-executor` skills, and the document rules in `CLAUDE.md` §3 and §4
- Added the change rule to `CLAUDE.md` §3 and pointed the other documents to it; replaced the `hld` skill with an `arch` skill that writes only `ARCHITECTURE.md`
- Moved file-specific rules from `CLAUDE.md` to `.claude/rules/` (design documents, stakeholder entries, README, AI log); triggers and safety rules stay in `CLAUDE.md`. Corrected a wrong section reference in the `pr-create` skill and made its checks cover every design document
- Artifacts: the files above, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Recommended one `ARCHITECTURE.md` and a separate LLD
- Set a limit of about 7,000 words for `ARCHITECTURE.md` in `CLAUDE.md`
- Left out the HLD's five-question analyses, its bias appendix and its list of applied refinements; they remain in the git history
- First changed the development plan's conflict rule to "the higher document wins"; replaced after the human's objection by "no level wins automatically: find which side is current, and ask if unclear"

### Human Decisions

- Each document has one level; a lower one does not deviate from a higher one
- Merge the HLD into `ARCHITECTURE.md` and keep its size limited
- One architecture skill, no `hld` skill

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-26)
- **Approval:** Approved by the project owner (stated 2026-12-26)

## ACT-035: Audit of the Claude Code instruction files, and a stress test with the skill

- **Date:** 2026-12-26
- **Tool:** Claude Code
- **Model:** Opus 5.6; Haiku for the stress-test personas
- **Activity Type:** Review | Modification | Testing

### Human Direction

- Ran `/doctor prompt-audit` on the instruction files, then asked to apply all proposed patches and suggestions
- Ran `/stress-test` on the local server with one ops lead, two desk users and four customers
- Noticed a shell still waiting after the run, then asked to fix `board.sh`
- Asked for a commit and a PR

### AI Execution

- Audited `CLAUDE.md`, the rules, skills and agents; reported 9 findings with patches and 7 flags
- `council-review`: removed references to a skill that does not exist, corrected agent counts and question numbers, replaced word caps and statistics with plain criteria, removed version history, and settled that PR reviews are in scope
- `lld`: replaced an undefined rule with "record the alternatives and why"
- `stress-test`: corrected instructions that could not run; the guard now honours quotes, accepts the `STRESS_RUN_DIR=` prefix, and blocks command substitution, `..` paths and redirects outside the run folder; it is declared in each agent's own frontmatter, and the agents no longer load `CLAUDE.md` (SD-52)
- Fixed invalid YAML in the `stress-ops-lead` agent and `stress-test` skill headers
- Deleted the unused `whatsapp-onboarding` skill (SD-16) and the empty `api-design` folder
- Checks: 58 guard cases, `council-review/tests/eval.sh`, and the stress scripts against a local dummy server.
- Stress test with 7 persona agents through the HTTP APIs: 633 requests, no 5xx. Re-ran or checked the main findings: 3 high, 7 medium and 9 low; listed the reports that were not reproduced or were already decided. No product code was changed
- `bin/api.sh`: added an optional `if-match` argument, because takeover needs the header and the desk agents could not send it; described it in the `stress-ops-desk` agent
- `bin/board.sh`: `post` now fails with a usage error when the message is passed the wrong way or nothing arrives on stdin within 5 seconds; it used to wait forever. Checked with 12 cases
- Artifacts: `.claude/skills/`, `.claude/agents/`, `.stress-test/runs/2026-12-26T092021/REPORT.md` (gitignored), `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Kept PR reviews as a use of `council-review`, where the skill contradicted itself
- Left the user-level `trace-review` skill unchanged, because it applies to every project
- Changed `api.sh` during the stress test instead of leaving takeover and the races untested
- Recommended looking first at why shipping writes did not complete

### Human Decisions

- Apply all proposed patches and suggestions

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-26)
- **Approval:** Approved by the project owner (stated 2026-12-26)

## ACT-036: Dev and production on Railway, and DEPLOYMENT.md

- **Date:** 2026-12-26
- **Tool:** Claude Code
- **Model:** Opus 5.5
- **Activity Type:** Deployment | Debugging | Documentation

### Human Direction

- Asked for the backend, frontend and database to be hosted on Railway in a dev and a production environment, with `DEPLOYMENT.md` written only once everything worked
- Ran every command at first and asked for them in `!` form; later let the AI run non-destructive commands itself
- First chose deploys from the branches `prod` and `dev`, cut from `main`; then switched to deploying from a terminal with `railway up`, keeping the GitHub Actions tests
- Asked for local `.env.dev` and `.env.prod` files
- Made the dashboard changes: service settings, GitHub source, builder, health-check path
- Asked that only the owner may push or merge to `main`, `dev` and `prod`
- Asked that no deployment URL appear in the repository, since it will be public and competitors could attack the live instance; chose new URLs for both environments, a clean PR, and deleting the `dev` and `prod` branches
- Asked for a commit and a PR

### AI Execution

- Read the Dockerfile, config, entry points, migrations and health checks, and planned one Railway project with two environments, each with web, worker and PostgreSQL
- Gave commands that keep secrets out of the conversation: keys generated or read from the env files and sent on stdin, and variable listings cut to names
- Found that `railway environment edit` only stages changes, and moved service settings to the dashboard
- Debugged the failing web health check: Railway checks `PORT` (default 8080), and an app listening on `::` is refused. Fixed with `PORT=8000` and `WEB_HOST=0.0.0.0`, confirmed by turning the check off, calling `/readyz` on the domain, and turning it back on
- Created dev as a copy of production with its branch, TMS key, encryption key and `APP_ENV` overridden at creation; checked without printing values that dev's variables match `.env.dev`, that its secrets differ from production's, and that its database is separate
- Checked both environments: `/healthz`, `/readyz` and the frontend return 200, `/docs` is hidden only in production, demo login works, and the worker polls the TMS
- Found that branch protection and rulesets are unavailable for this private repository on a free plan; the owner is its only collaborator
- Pointed out that a URL removed from the files stays in the first PR's history once the repository is public, and proposed new domains
- Wrote `DEPLOYMENT.md` with terminal deploys and no URLs; updated ARCHITECTURE.md §10, §11 and Q12, the requirements line on hosting, README, and SD-57
- Artifacts: `DEPLOYMENT.md`, `ARCHITECTURE.md`, `PROJECT_REQUIREMENTS.md`, `STAKEHOLDERS_SIMULATION.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Created the services empty, so nothing deployed before its settings existed
- Kept `DATABASE_URL`, `WEB_HOST`, `WEB_PORT` and `PORT` out of the env files, so a sync cannot overwrite them
- Runs migrations and seeds as the web pre-deploy command, because all three are safe to repeat
- Recommended eval hooks on in production only; the owner chose both (SD-57)
- Recommended waiting for CI in production only; the owner first chose both, then dropped deploys from GitHub
- Recommended keeping the GitHub Actions tests when deploys moved to the terminal; the owner agreed

### Human Decisions

- Railway as the host; deploys with `railway up` from a terminal; local `.env.prod` and `.env.dev`
- A separate TMS tenant key per environment; one shared LLM key
- Eval hooks on in both environments (SD-57)
- Keep the GitHub Actions tests
- Only the owner may push or merge to `main`, `dev` and `prod`
- No deployment URL in the repository; new URLs for both environments

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-037: Hosting cost analysis by block (COST_ANALYSIS.md)

- **Date:** 2026-12-26 to 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5; Opus 5.6 for the check on 2026-12-27
- **Activity Type:** Analysis | Documentation

### Human Direction

- Asked for a hosting-only (Railway) cost analysis of the major blocks, leaving LLM cost out
- Asked for no assumed prices: each kind of operation (DB write, API call, memory and so on) gets a relative weight
- Asked for it in `COST_ANALYSIS.md`
- Asked for a review of ACT-037 and ACT-038, then a commit and push to `main`

### AI Execution

- Read ARCHITECTURE.md, DEPLOYMENT.md and the worker, job runner, heartbeat, SSE, poller, rate-limiter and repository code to count the operations of each block
- Defined three separate units (baseline memory-hours, activity cost units, storage) and relative weights for each operation; worked out the cost of each block per day at pilot scale, with unknown traffic as variables
- Found that most activity cost (about 96% after the corrections below) does not depend on customer traffic: the rolling sweep updates every open NDR's row about 96 times a day, and the job runner's 1 s fallback poll runs all day
- Checked the figures against the code on 2026-12-27 and corrected two: the fallback poll runs in 8 slots, not one (measured: 48 idle claims in 5.5 s), and the cursor poll also updates the rows it reads. Background loops, not ingestion, are now the largest block. Also corrected the trade-off of a longer fallback poll: it delays retries and timers too
- Artifacts: `COST_ANALYSIS.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- The weights and the example traffic values (p, t, q, C) are illustrative, and are to be calibrated against a week of Railway usage
- Listed levers (stale-only sweep refresh, a longer fallback poll, dev down when idle, a slower heartbeat, fuller live events), none of them built

### Human Decisions

- TBD

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-27)
- **Approval:** TBD

## ACT-038: NDR ingestion: fault analysis, proposed design and a problem brief

- **Date:** 2026-12-26 to 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6
- **Activity Type:** Analysis | Documentation

### Human Direction

- Raised that ingestion can break in production, and supplied facts about the feed: stable order, new NDRs always at the end, IDs without order, at most 30 new a minute in the sandbox, an open count that can double in a day
- Asked for a self-contained problem brief for someone without access to the repository or the TMS API

### AI Execution

- Found on the local instance that 11 new NDRs were never stored: an unknown `reason_code` rejects the whole page, the ID prefix rule would skip them anyway, and the count mismatch keeps full sweeps running
- Simulated reading from the end of the feed, a binary search for closures, and the direction of the first read; found that forward reads can lose an NDR when another closes between two pages
- Wrote the brief with a fake TMS to test against, and left out internal names, URLs, keys and real IDs
- Corrected a wrong saving in `COST_ANALYSIS.md` (the sweep's row updates are already one statement)
- Artifacts: `local/ndr-ingestion-problem.md` (not tracked), `COST_ANALYSIS.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Recommended reading backward from the last page, comparing the open count with `total`, and a full read only when they differ; not built
- Recommended the reschedule flow plus an alert for an unknown reason code; the owner has not decided
- Set the engineering targets, their order of importance and the technology limits in the brief

### Human Decisions

- TBD

### Human Review

- **Reviewed:** Yes, by the project owner (stated 2026-12-27)
- **Approval:** TBD

## ACT-039: Handling of unfamiliar reasons and languages, and the agent's scope

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6
- **Activity Type:** Analysis | Documentation | Design | Implementation | Testing

### Human Direction

- Found that the TMS sandbox accepts any reason code and language, and asked what our system does with them
- Limited the work to handling after an NDR is stored; ingestion is separate work. First planning only, then asked for design, code, tests, documents, a commit and a PR, using subagents
- Designed the approach: read the meaning of the code and the remark, use only the remark when the code is gibberish, and otherwise ask the customer a general question that shows the order
- Asked for the agent's scope to be decided and documented
- Corrected the scope list: off-topic chats and abuse are in scope, because the agent handles them itself

### AI Execution

- Ran the real worker on a throwaway database: a stored NDR with an unknown reason is never contacted, an unknown language opens in English, and off-topic messages never end the chat
- Read two pages of the live sandbox feed (read-only) to see which values it returns
- Recorded SD-58 to SD-63 and updated the requirements, including the list of what the agent handles and what goes to ops
- Designed the change and wrote the shared types, then ran three subagents on separate files: understanding and LLM; conversation engine; texts, console and metrics. Reviewed and integrated their work
- Built: reading an unfamiliar reason with the LLM, the general question flow, wrong-number and other-request hand-overs, the off-topic close and reopening, migration 0005, texts in four languages, the console view of the raw and the understood reason
- Checked with the live model on synthetic data, for about 0.02 US dollars in total: 33 of 33 smoke cases, 50 of 50 sampled gold conversations, and 20 full conversations against a fake TMS. All 300 gold conversations with the offline stand-in: 299 pass, the same as before the change
- Found and fixed on the way: the Tamil answer "wrong number" was masked as an address, so the model never saw it; the purge left addresses in the stored template values (`main` had this for confirmed addresses); STOP in a closed chat with a newer conversation for the same NDR broke a database rule
- Artifacts: `STAKEHOLDERS_SIMULATION.md`, `PROJECT_REQUIREMENTS.md`, `ARCHITECTURE.md`, `docs/lld/`, `docs/wording-review.md`, `README.md`, `AI_USAGE_LOG.md`, `app/`, `frontend/src/`, `tests/`, `eval_harness/`, `scripts/`

### AI Decisions / Recommendations

- Recommended sending reasons the customer can't fix straight to ops, leaving the house number out of the first message, and closing on the third off-topic message in a row; the owner accepted all three
- Built the scope list by applying the owner's rule to earlier decisions
- Raised four open points (SD-62); the owner accepted three
- Pointed out that a rule against chats returning from ops would reverse SD-22(c); the owner kept SD-22(c)
- Proposed where resuming does not fit (SD-63); the owner accepted all three
- Raised four details that came up while building (SD-64) and recommended keeping them as built; the owner accepted
- When the model is unsure or down, the general question is asked instead of guessing a reason

### Human Decisions

- SD-58 to SD-64
- SD-22(c) stays: the agent resumes after a late reply; the rule against it was dropped

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-040: Ingestion redesign: solution review, design, phase 14 plan and build

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6
- **Activity Type:** Analysis | Design | Documentation | Implementation | Testing

### Human Direction

- Worked out a solution to the problem brief (ACT-038) in a separate AI session and asked for subagents to analyse it
- Rejected two simplifications proposed by the AI: the TMS is the source of truth, so our own open count must not be used as a sign of closures
- Confirmed that the closed list is never purged
- Asked for a design and a new phase in the development plan, because the work takes several sessions
- Approved phase 14 after merging PR #25
- Chose how the console shows feed records that can't be used (SD-65), and asked to commit without a PR and to complete the remaining steps
- Shut down dev and production

### AI Execution

- Three subagents reviewed the solution: one tried to break it, one rebuilt and measured it, one compared it with our code. They found that it holds in normal use, and that overlapping pollers, an empty answer and an insert in the middle could close open NDRs by mistake
- Simulated the final design: 20 one-day runs at each of three sizes, and 23 fault cases. The simulation caught an error in a draft (a long read back that never ends with a short deadline)
- Wrote the design (ARCHITECTURE, LLD 01, 02, 03, 05, 08), phase 14 in four steps, DEV-033 and SD-65
- Built step 1: every feed record is read and stored on its own, unusable ones are kept sealed in a table of their own with an alert, and an ID may have any form. Both test suites pass. On the live sandbox, the 24 NDRs that had been skipped were stored and got their opener
- Found an error in the design while building: marking stored rows in the first migration would have hidden the closures of NDRs stored before step 2. The migration was split
- Built steps 2 to 4: the new poller with its state in PostgreSQL, catch-up after downtime, write-back that leaves the TMS status alone, and a simulation that runs the real poller through days of traffic with faults and crashes
- Took out eight rules of the poller one at a time, in a copy, to see whether a test fails; made two tests stricter because of it
- Live check on the sandbox: first load, new NDRs, an RTO noticed as a closure, a stop of 12 minutes
- Held back the clean-up migration while the deployed version still read one of the old columns, and wrote it once dev and production were shut down
- Artifacts: `ARCHITECTURE.md`, `docs/lld/`, `docs/development/`, `docs/deviations.md`, `STAKEHOLDERS_SIMULATION.md`, `README.md`, `AI_USAGE_LOG.md`, `app/`, `tests/`, `local/ingestion-sim/` (not tracked)

### AI Decisions / Recommendations

- Look an NDR up in the TMS when a sweep's result is in doubt, instead of closing it or waiting
- Only the poller sets the TMS status of an NDR; write-back no longer does (follows SD-55)
- Store records that cannot be used in a table of their own
- Build on PR #25, which already handles any reason code after an NDR is stored

### Human Decisions

- The TMS is the source of truth for closures; the closed list is never purged
- Phase 14 approved
- SD-65: the console shows how many feed records can't be used, with their NDR IDs

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-041: Plan for an eval mode with our own TMS simulation, and a fix for lost house numbers

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6; seven Haiku subagents for ideas only
- **Activity Type:** Analysis | Implementation | Testing

### Human Direction

- Asked for a new eval mode: our own TMS simulation with 4,000 NDR events (2,000 existing, 2,000 new) and 1,500 test cases, half on each, run with the real LLM
- Asked for more categories, from sensible to extreme gibberish, using Haiku subagents, and whether the code needs major changes
- Asked that a later run starts from the same state, with all timestamps moved to the day of the run
- Asked for implementation in a separate worktree

### AI Execution

- Seven Haiku subagents, each with its own angle and without the existing category list, returned 308 raw ideas; merged them into 16 groups
- Ran 85 unusual chats through the existing harness with the live model on invented data, for about 0.015 US dollars. They showed six kinds of problems, the first being that a house number was lost when the address came in several messages
- Showed that the gold results depend on the weekday of the start date: 299 of 300 pass from a Monday, about 250 from a Friday or Saturday
- Fixed the lost house number in the address parser, with tests that failed before the fix
- Artifacts: `app/domain/address.py`, `app/domain/data/`, `tests/`, `docs/lld/07-domain-rules.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Recommended a pilot of 150 cases before the rest, and building it after phase 14 step 2, which changes the fake TMS
- Recommended starting every run on a Monday, so that "tomorrow" never falls on a Sunday by chance
- Joins address messages instead of replacing line 1; only a corrected number or a whole new address replaces what was sent

### Human Decisions

- Plan (a): fix the lost house number first, then the pilot, then the rest. Pass mark 90% overall, and 100% for STOP, no promises, polite close, no write before a yes and no customer data in a prompt

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

---

## ACT-042: Simulated eval mode with 4,000 NDRs and 1,500 chats

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6; 21 Sonnet subagents wrote NDRs and chats (six for the pilot, fifteen for the rest)
- **Activity Type:** Implementation | Testing | Documentation

### Human Direction

- Said to build the harness and the 150 pilot cases of the plan in ACT-041, on a branch without a worktree
- Asked for subagents to write the new NDRs and the test cases
- After the pilot: asked for the other 1,350 cases and a PR, with no fix to the agent, only to test cases; stopped the live run of all 1,500

### AI Execution

- Built `eval_harness/simulated/`: a simulated TMS with the client's 2,000 NDRs and 2,000 new ones, times that move with the day of the run, a feed test, scripted chats with scoring by code, and a report page
- Six subagents wrote 150 cases (75 on existing and 75 on new NDRs) and the pools of reasons, from the requirements and decisions only; the main session reviewed every case and corrected or replaced those that were unclear in themselves
- Live runs with DeepSeek on synthetic data, for about 0.3 US dollars at most: 140 of 150 chats passed, and 3,984 of 4,000 NDRs were read and opened as expected. The same chats started twelve weeks later gave the same results, apart from two that vary from run to run
- Fifteen subagents wrote the other 1,350 cases, 675 on existing and 675 on new NDRs. They were checked by code (format, numbers used once, no prompt examples, invented phone numbers, bookable days, order of the writes), and the main session read about 100 of them
- One critical finding of the pilot: a customer who sends the same day twice gets a booking without having said yes. No product code was changed
- Live run of all 1,500 chats: 1,353 passed (90.2%), 17 critical findings, 6 min 28 s, 0.21 US dollars on the provider's dashboard. The main session read the failed chats: six critical findings are real
- Corrected the eleven faults on the test side after that run: six cases with a missing or wrong value, one that expected a reminder the design does not send, and the consent check, which was too strict for four chats. Checked with unit tests and the stand-in model, not with a new live run
- Wrote `docs/EVAL_REPORT.md`: outcome accuracy 94.4%, cost per rescued shipment 0.00022 to 0.00045 US dollars, causes of the failures and recommended fixes, none of them built. Corrected it after the human asked whether the prompt or the model was at fault: 20 failures come from the masking, not from the model
- Artifacts: `eval_harness/`, `scripts/eval-harness.sh`, `tests/integration/fake_tms.py`, `tests/unit/test_eval_simulated.py`, `docs/lld/10-http-api.md`, `docs/lld/README.md`, `ARCHITECTURE.md`, `README.md`, `STAKEHOLDERS_SIMULATION.md`, `PROJECT_REQUIREMENTS.md`, `docs/deviations.md`, `docs/development/CURRENT_STATE.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Proposed SD-66 to SD-73 for situations that no decision covers, later SD-74 to SD-76, and SD-78 after the full run
- Counts a write before the customer's yes as critical, also when the agent had asked for a yes

### Human Decisions

- Checked the pilot. Decided SD-66 to SD-73: the recommendations, except that items are always named (SD-69) and that messages about danger are out of scope and steered back to the delivery (SD-68)
- Accepted all three recommendations of SD-74 to SD-76
- The problems found are not to be fixed now
- Decided SD-78 as recommended (one reminder, then ops), and said not to build anything now, only to recommend
- Asked for the live run of all 1,500, then for the eleven corrections and the new question, and for a report with outcome accuracy, cost per rescued shipment and recommended fixes; then asked how many failures are prompt or model, and which other models could be used

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-043: Stress-test simulation against a fake local TMS

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5

### Human Request

- A local-only stress test in simulation mode with an ops lead, ops desk, customers and an NDR event creator, against a fake local TMS instead of the real one, because the real TMS may not show the scenarios the fake one can
- The app starts with the 2,000 existing open NDRs; the creator keeps adding NDRs on the fly, drawn from all 2,000 new eval events; someone at the TMS updates NDRs with our tenant key
- A batch API so that new NDRs can be sent 40 at a time. A new skill named `stress-test-with-fake-tms-simulation`
- Then: up to 16,000 new NDRs, at 500 a minute by default; one Sonnet customer agent with a persona that plays many customers instead of one agent per customer; 60% of customers answer, the other 40% may answer or ignore; shorter waits before the reminder and the handover for the simulation

### AI Execution

- Built `.claude/skills/stress-test-with-fake-tms-simulation/`: `SKILL.md` (lead playbook), `bin/sim_tms.py` (the integration-test fake TMS with one tenant, the 2,000 existing NDRs, sandbox faults and `/_sim/*` controls including `/_sim/ndr/batch`, logging every TMS-side change as the truth), `bin/tms_actors.py` (creator in bursts and trickles with the webhook hint, and TMS churn), `bin/tms.sh`, `bin/up.sh` (fresh `ndr_stress` database, app on 8010 configured from the environment, `.env` untouched) and `bin/down.sh`
- Added the `stress-tms-operator` persona, and an optional `--also` argument to the shared `guard.sh` so that only this persona may run `tms.sh`; without arguments the guard is unchanged
- Added `bin/customer_crowd.py` (every customer the TMS has, over the chat APIs: 60% answer, 20% late, 20% never by phone hash; case lines or reason lines in the customer's language; `crowd/stats.json`), the Sonnet `stress-customer-crowd` agent fed from a queue the crowd fills and gives back when unclaimed, `--max-new` and the 500-a-minute default in the creator, and `--reminder`/`--handover` in `up.sh`
- A 7-minute run at 100 new NDRs a minute with the crowd: 2,610 customers, 1,127 answered, 2,313 customer messages, no write applied twice. The app fell behind: ingest lag p95 317 s and growing, 487 conversations waiting in WRITING behind the 30-a-minute TMS limit, and none of 1,467 reminder jobs ran, because higher-priority jobs kept the worker busy. Reported to the user; no product code was changed
- Checks: 12 guard cases; the controls by hand; a run of about three minutes in which the app loaded 2,048 NDRs (including a batch of 40) through random 500s and opened a conversation for each, a customer signed in and saw a Tamil opener, and `down.sh` stopped everything behind the kill switch. No run with the personas yet
- Artifacts: `.claude/skills/stress-test-with-fake-tms-simulation/`, `.claude/agents/stress-tms-operator.md`, `.claude/agents/stress-customer-crowd.md`, `.claude/skills/stress-test/bin/guard.sh`, `STAKEHOLDERS_SIMULATION.md`, `README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Proposed SD-77 (the lead owns the TMS side, blind to the app) and SD-79 (the crowd with one Sonnet agent)
- New NDRs get a unique phone each, so each is a new customer; repeat customers are a separate TMS action
- The `/_sim/*` controls are not rate-limited and never fail at random, because they stand for people inside the TMS; a TMS-side RTO goes through the rate-limited `/v1` API

### Human Decisions

- Decided SD-77 as recommended; asked for all 2,000 new events and for the batch API
- Chose the scripted crowd with one Sonnet agent (SD-79); set 16,000 NDRs, 500 a minute and the 60/40 split

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-044: More LLM models and 500 cases for comparing them

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.6 (model research), Sonnet 5.6 (build)

### Human Request

- Find out which models could be used besides DeepSeek, including Gemma, GLM, Kimi, Sonnet, and Haiku at a higher effort
- Get the codebase ready for Haiku, Sonnet, Sarvam and GPT-6 Luna, create 500 more test cases to test the models with, and give links for the API keys
- Then: skip OpenAI for now because of payment issues; test only Haiku, Sonnet, DeepSeek and Sarvam
- Pasted Sarvam's setup instructions, which ask for one working API call

### AI Execution

- Read the providers' documents and compared price, reasoning settings, JSON support and data terms
- Added six registered models next to `deepseek-flash`: Haiku 5.5 (reasoning off, medium, high), Sonnet 5.6, GPT-6 Luna and Sarvam 105B Conversations, with their request, usage, error, price and limit modules, a key per provider and mock-transport tests
- Wrote 500 chats on existing and new events, 125 in each of the four languages. Ran them through the application with a stand-in that returns the intended meaning of every message: 495 pass, and the other five fail because the masker hides dates or ordinary words as an address
- Saved the Sarvam key to the git-ignored `.env`. Used the existing OpenAI-compatible client, so the `sarvamai` package was not added
- One real call each with DeepSeek, the four Claude setups and Sarvam, all valid. GPT-6 Luna is not tried on the real API. No accuracy run with any new model yet
- Artifacts: `app/llm/`, `app/config.py`, `eval_harness/`, `tests/unit/`, `.env.example`, `.importlinter`, `pyproject.toml`, `uv.lock`, `README.md`, `docs/lld/06-understanding-llm.md`, `docs/lld/10-http-api.md`, `docs/lld/README.md`, `AI_USAGE_LOG.md`

### AI Decisions / Recommendations

- Keep `deepseek-flash` as the model in use; the others are for comparison
- Report Sarvam's rupee prices in USD at the 90 INR of SD-49
- Fix the masker before comparing models, because it fails some cases for every model

### Human Decisions

- Chose the models to test, and left GPT-6 Luna out for now
- Provided the Anthropic and Sarvam keys

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-045: The fixes recommended by the eval report

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Sonnet 5.6

### Human Request

- Commit and open a pull request for the model work, then work on the recommended fixes of `docs/EVAL_REPORT.md`
- While this ran: give links to the prompts used in the system

### AI Execution

- Built fixes 1 to 8 and 11, 13 and 14: no write on a doubtful yes, STOP inside a longer message while an address is collected, one rate-limit wait for writes and the pincode check, names in other scripts, less over-masking, a fuller yes, the day kept when online payment is declined, `cod` spelled any way, a better address parser, requests after a booking sent to ops, braces in item names
- Fixes 10 and 12: new prompt versions `read_reason_v2` and `understand_v3`
- Fix 9: built SD-66 to SD-76 and SD-78, with three new intents, three new fields in the model's answer, four new messages in four languages, and a check of the courier remark for a lost or damaged parcel
- Checked with unit and integration tests and with chats whose readings were supplied by hand or by a stand-in. No real model was called, and the new wording is not reviewed by a native speaker
- Artifacts: `app/`, `tests/`, `eval_harness/simulated/cases/`, `ARCHITECTURE.md`, `docs/lld/`, `docs/deviations.md`, `docs/EVAL_REPORT.md`, `docs/wording-review.md`, `STAKEHOLDERS_SIMULATION.md`, `README.md`

### AI Decisions / Recommendations

- Allow 35 s for the pincode check as well as for a write, and change the one chat that expected the old limit
- The agent says no more after the message about a death (SD-80, proposed)
- A request for a language we don't have still goes to ops (SD-81, proposed)
- Five of the decided rules are not recognised while an address is being collected, because no model reads it (DEV-035, proposed)

### Human Decisions

- Asked for the report's fixes to be built
- Reviewed the result and approved committing it. SD-80, SD-81, DEV-034 and DEV-035 are still proposed: the review did not decide them

### Human Review

- **Reviewed:** Yes, by the project owner
- **Approval:** Approved to commit and open a pull request

## ACT-046: Comparing models, and the first fixes from that comparison

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5 (lead), Sonnet 5.5 (three subagents)

### Human Request

- Compare the live runs of DeepSeek Flash, Claude Haiku 5.5 and Sarvam: cost, chats both models pass or fail, chats only one passes, the root causes of failures, and whether a prompt for each model would help. Put the findings in `docs/EVAL_REPORT.md`
- Then, with Sonnet subagents: narrow the prompt rules that misfire, fix the harness privacy guard and the address parser, and add a rate limiter (Sarvam allows 60 requests a minute). Update the docs, commit and open a pull request. The owner reruns the three models

### AI Execution

- Read every failed chat of both runs and gave each a cause (section 8 of the eval report)
- Found that the Sarvam run is not a score: almost every call was refused by its rate limit, and the refused calls used up the call budget
- Three subagents built: prompt `understand_v4` (narrower SD-70, SD-66 and charges rules), a name guard in the harness that lets day and time words through, "No" and "Post Box No" kept in line 1 and lead-ins with a colon dropped, and a requests-a-minute limiter with a wait on Retry-After and a call budget that counts only answered calls
- Checked with the unit and integration tests and the free stand-in. No real model was called
- Artifacts: `docs/EVAL_REPORT.md`, `app/llm/`, `app/domain/address.py`, `app/understanding/masker.py`, `eval_harness/`, `docs/lld/06`, `07`, `10`, tests

### AI Decisions / Recommendations

- Tune DeepSeek first: it is more accurate, cheaper per rescue and faster
- Fix the shared prompt before writing a prompt for each model, then add only a short section for each model, checked on a held-out half of the chats
- The limiter uses real time, not the harness's virtual clock, because the provider counts real minutes

### Human Decisions

- Chose the fixes to build and that the owner reruns the models

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-047: The rerun of three models, a fix of the rate limiter, and prompt understand_v5

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5 (lead), Sonnet 5.5 (three subagents)

### Human Request

- The owner reran the three models; Sarvam failed again. Find out why, compare each model with its older run, find regressions, and estimate the cost of Haiku at medium effort. No runs by the AI

### AI Execution

- Subagents compared the DeepSeek and Haiku runs with the older ones, and fixed the rate limiter, which let a minute's calls go in a burst
- Wrote prompt `understand_v5`: a question alone is not agreeing to pay online (two chats wrote a switch without a yes), an address named as theirs is not a new one, a cancellation because it is cheaper elsewhere is a cancellation, more wordings of STOP
- Added section 9 to the eval report. No real model was called
- After the owner's fourth run (DeepSeek on `understand_v5`, Haiku at medium effort), three subagents read the failures, and section 10 of the eval report gives the result, the causes and fixes 22 to 29

### AI Decisions / Recommendations

- The first limiter (a sliding window) let 60 calls go at once and then refused the rest for nearly a minute; it now spaces calls one every 60 / limit seconds, and the harness lowers `--parallel` to fit the call timeout
- Only the prompt is changed for the write without a yes. The code still takes `accept_prepaid` while confirming as the yes
- A word list for STOP in other words is left to the owner, because it opts customers out without a model

### Human Decisions

- The owner runs the models
- DeepSeek Flash in production, Claude Haiku 5.5 at medium effort as the fallback (T33), on the AI's recommendation from the fourth run

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-048: A script that drives demo usage, and forty demo desk users

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Sonnet 5.5

### Human Request

- A reproducible script that, on a fresh deployment, drives demo usage on the 2,000 NDRs: 40% chat with the agent, 30% never reply (reminder, handover, half write to ops once), 30% reply once after the reminder (40% of them worked by a desk user). Inputs: the platform URL, the reminder wait and the ops wait
- Forty demo desk users instead of five
- The desk-worked customers split into a new delivery, online payment, a new address, STOP, and a customer who ignores the desk user (10%, the chat stays open)

### AI Execution

- Wrote `scripts/demo_usage.py`: fixed split by a seeded shuffle, customer chats taken from the eval harness cases, console, chat and desk calls over HTTP only, a report in `local/demo_runs/`
- Changed `seed-demo-users` to forty desk users (`demo_desk`, `demo_desk2` to `demo_desk40`)
- Tried the script on a local run with a fake TMS and short waits, on a small share of the NDRs

### AI Decisions / Recommendations

- The script cannot change the platform's waits, so it takes them as inputs and only waits that long
- It refuses a platform that has been used already, unless `--force`
- Desk users book a re-delivery through the console action and then mark the conversation resolved

### Human Decisions

- The split of the NDRs, the inputs of the script, and forty desk users (SD-50 amended)

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-049: Final doc cleanup

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Sonnet 5.5

### Human Request

- Check the repository against the brief and fix what a reader of the repo would get wrong
- Do the work on a new branch, with neutral names for the branch and commits

### AI Execution

- Compared the brief with the README, `PROJECT_REQUIREMENTS.md`, `docs/discovery.md` and the code layout
- Added a short summary, a requirement coverage table and a repository map to `README.md`
- Replaced the stale `M2–M6, G1–G2, B1–B3 | ⬜` row of the feature status with one row per item
- Ticked the coverage checklist in `PROJECT_REQUIREMENTS.md` §8, except B1

### AI Decisions / Recommendations

- B1 stays unticked: voice calls are out of scope (SD-17)
- Ticks mean built and covered by tests, not checked on the live link
- No business rule changed, so no SD entry is needed

### Human Decisions

- The branch and the scope of the cleanup; no other decision recorded

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-050: A bake-off of PII detection tools, and pattern fixes in the masker

- **Date:** 2026-12-27
- **Tool:** Claude Code, with Sonnet subagents
- **Model:** Opus 5.5 (lead), Sonnet 5.5 (subagents)

### Human Request

- Find open-source PII tools that could mask Indian customer data better than our own masker, test the promising ones, and give an opinion
- A trade-off table with the current masker as one option, including size and cost, and what Railway would need

### AI Execution

- Subagents built 489 invented messages (English, Hinglish, Hindi, Tamil, mixed) with 505 labelled PII spans and a scorer, all outside the repo
- Scored the current masker, Presidio, GLiNER PII models, IndicNER and xlm-roberta NER, each alone and after our masker
- Added patterns to `app/understanding/masker.py` for phones in any grouping, landlines, PAN and GSTIN, with unit tests: leaked spans fell from 15.0% to 11.9% with no more plain words hidden
- Recorded T34 and Q13 in `ARCHITECTURE.md` and updated `docs/lld/06-understanding-llm.md` §3.4

### AI Decisions / Recommendations

- No tool alone beats our masker; a name model after it (xlm-roberta or GLiNER) cut leaks to 4.8% or 2.8% but hides more plain words and adds 0.6 to 2.2 GB of memory to each process
- PAN and GSTIN go to `[number]`, so the prompt needs no new placeholder
- The test set is from templates and the tools were tuned on it, so the model figures are optimistic

### Human Decisions

- Code-only masking (option B), for cost; no name model (T34)

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-051: The first full fake-TMS stress run, and fixes to the simulation skill

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5 (lead); Sonnet 5.5 (customer agent); persona agents on their own configured models

### Human Request

- Run `/stress-test-with-fake-tms-simulation` with the full defaults
- Then fix the problems the run found in the skill, on a new branch, and open a PR

### AI Execution

- Ran the simulation for 33 minutes on this machine: 16,499 new NDRs on top of the 2,000 existing ones, TMS churn, a fault storm, a 2-minute TMS outage, 5 desks, an ops lead, a TMS operator and the Sonnet customer agent
- Wrote the report in the gitignored run folder; it is not in the repo
- Fixed the skill:
  - The crowd now queues a customer for the Sonnet agent only once its chat has opened. Under load the agent had been waiting on customers the app had not reached.
  - Queue entries carry the 10-digit `login` and the thread ids
  - `crowd/stats.json` adds `waiting_for_chat` and `waiting_for_chat_s`, because the ingest lag only counted customers who got a chat
  - The fake TMS's `POST /_sim/faults` no longer answers 422 when the body has `by`
  - `up.sh --db` creates a database with another name, so a new run need not drop the last run's
  - `SKILL.md` has a guard check the lead runs itself, and says to resume persona agents rather than spawn new ones
- Checked the fixes in a short run on spare ports with a throwaway database, then dropped that database

### AI Decisions / Recommendations

- No app code changed. The run's app findings are in the report for the user.
- `--db` must start with `ndr_stress`, so the option can never drop another database

### Human Decisions

- Full defaults for the run; a new branch, then commit and PR for the skill fixes

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD

## ACT-052: Show the customer who is answering, and keep a taken-over thread open

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Sonnet 5.5
- **Activity Type:** Code | Documentation

### AI Execution

- Traced the "closed" note to `open = state <> 'CLOSED'` in the thread query, which ignored the conversation mode
- Made a human-mode thread open, passed `mode` and `from_desk` to the customer chat, and added a banner and per-message labels
- Added SD-82 (Proposed) for the wording and updated LLD 10
- Later, on request, added a home-page dropdown of the demo logins with passwords (SD-84, Decided by the owner)
- Later, on request, showed console costs in rupees at 1 USD = ₹92 in the frontend only (SD-83, Decided by the owner)

### Human Decisions

- Human reported the bug, asked for the estimate, and told the AI to fix it
- Wording and labels are not decided (SD-82)
- Human set the rupee rate (92) and asked for the frontend-only conversion

## ACT-053: Worker lanes and a backlog alert, after the stress run

- **Date:** 2026-12-27
- **Tool:** Claude Code
- **Model:** Opus 5.5

### Human Request

- Make the fixes from the stress run that do not need heavy testing but have good impact; new branch, commit and PR

### AI Execution

- Read the kept `ndr_stress` database from the run (ACT-051). At the stop all 8 job slots held `write_retry` jobs waiting in the TMS rate limiter, 2,857 first contacts and 3,502 reminders were queued, and no first contact ran after the third minute
- Added lanes to the job runner: one slot only for first contacts, NDR closed and the no-reply timers; `write_retry` on at most a quarter of the slots; priority order unchanged inside a lane (LLD 04 §3.2, T35)
- Added the setting `WORKER_CONCURRENCY` (default 8, as before)
- Added the alert `jobs_backlog`, raised by the web process when a due job waited more than 5 minutes, with counts per kind
- Added 4 integration tests; updated LLD 04, LLD 01, the LLD config table, `ARCHITECTURE.md` §2.2 and T35, `README.md` and `.env.example`

### AI Decisions / Recommendations

- Left out, as they need heavier testing:
  - re-queueing a write instead of waiting in the limiter inside a slot
  - priority ageing, which sorts on every claim
  - spending less of the TMS budget per write
- Proposed by AI: the lane sizes and the 5-minute threshold
- No business rule changed, so no SD entry is needed
- Two tests fail or are flaky without these changes too:
  - `test_demo_passwords_hash_with_argon2id` still expects 5 demo desk users (ACT-048 added 40)
  - `test_a_process_that_dies_all_the_time` failed once and passed on a rerun, with and without the change

### Human Decisions

- Only low-risk, high-impact fixes; a new branch, commit and PR

### Human Review

- **Reviewed:** TBD
- **Approval:** TBD
