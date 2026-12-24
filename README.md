# ndr-rescue-agent

An agent which solves the RTO (return-to-origin) problem for Delhivery by rescuing failed deliveries (NDR). Built for the Accio India AI Open 2026-27 Hackathon.

## Setup

TBD — prerequisites, install, run, test.

```bash
cp .env.example .env   # then fill in real values; never commit .env
```

## Environment variables

See [`.env.example`](.env.example).

| Variable | Description |
|----------|-------------|
| `APP_ENV` | `development` or `production` |
| `LLM_API_KEY` | API key for the LLM provider |
| `DATABASE_URL` | Database connection string |

## Test logins

Demo-only accounts with fake credentials.

| Role | Username | Password |
|------|----------|----------|
| Customer (web chat) | Any customer phone number from the NDR data (10 digits) | None: sign-in is by phone number only, for the hackathon (SD-16) |
| Desk (ops console) | TBD (created by `cli seed-demo-users` when built) | TBD (fake, demo-only) |
| Ops lead (ops console) | TBD (created by `cli seed-demo-users` when built) | TBD (fake, demo-only) |

## Feature status

| Feature | Status | Notes |
|---------|--------|-------|
| Requirements doc (`PROJECT_REQUIREMENTS.md`) | ✅ | Drafted; needs checking against the original brief |
| M1 Discovery note (`docs/discovery.md`) | ✅ | Cut to the five required sections after first draft ran past 2 pages; open items marked TBD |
| Architecture (`ARCHITECTURE.md`) | ✅ | Approved by the project owner (2026-12-24). Polling and rate-limiter design revised after two review concerns and the revision approved (2026-12-24); HLD refinements R1–R8 accepted and applied (2026-12-24); customer channel moved from Telegram to WhatsApp Cloud API (SD-16), WhatsApp design not yet reviewed; tech stack (Python + FastAPI, DeepSeek or Gemini) chosen by the project owner (2026-12-24); WhatsApp dropped for a web chat in the same frontend as the console (SD-16), behind a provider-neutral channel interface; open questions listed in §14 |
| Stakeholder decisions (`STAKEHOLDERS_SIMULATION.md`) | 🚧 | SD-01 to SD-26 decided (SD-16 changed to a web chat); SD-27 (opt-in assumed at checkout) and SD-28 (demo allow-list) decided; SD-27 to SD-29 no longer apply after WhatsApp was dropped (SD-16); SD-30 (script per language) and SD-31 (eval traffic in metrics) decided; how graders see a reminder (Q13) kept open |
| High-level design (`docs/hld/HLD.md`) | ✅ | Accepted by the project owner (2026-12-24): process placement, state machines, data flows, API contracts, NFR budgets, 10x analysis. Revised for WhatsApp Cloud API (webhook, send contract, templates, 24-hour window, demo allow-list); the WhatsApp parts are not yet reviewed |
| Low-level design (`docs/lld/`) | 🚧 | Drafted (2026-12-24), revised the same day for the project owner's decisions (web chat instead of WhatsApp, script per language, metrics by channel, DeepSeek or Gemini, plain message text); not yet reviewed. Index plus 10 module files: schema, TMS client and limiter, ingestion, jobs, conversation engine, understanding and LLM gateway, domain rules, write-back, customer channels, HTTP API and frontend routes |
| WhatsApp Cloud API onboarding | ⬜ | Dropped by the project owner (2026-12-24): the customer channel is a web chat (SD-16) |
| Development plan (`docs/development/MASTER_PLAN.md`) | 🚧 | 13 phases with tests and acceptance criteria, plus `docs/deviations.md`; waiting for the project owner's approval; no code yet |
| M2–M6, G1–G2, B1–B3 | ⬜ | See checklist in `PROJECT_REQUIREMENTS.md` §8 |

## AI usage log

| Date | Tool | Used for | What I did myself | Human review |
|------|------|----------|-------------------|--------------|
| 2026-12-22 | Claude Code (Sonnet 5.5) | Scaffolded CLAUDE.md, .gitignore, .env.example, README and ARCHITECTURE skeletons | TBD | Reviewed by repo owner |
| 2026-12-23 | Claude (model TBD) | Drafted `PROJECT_REQUIREMENTS.md` (requirements, API spec, checklist) from the hackathon content | Extracted the hackathon website content and supplied it as input | Reviewed by Yuvraj Singh; see next entry |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Applied review feedback to `PROJECT_REQUIREMENTS.md` | Wrote the review points; will define the cost-metric inputs and "rescued" criteria | Yuvraj Singh removed informal wording and hackathon dates/repo rules from the main body, required names to live in one stakeholder table, supplied the cost-metric definitions, and had hackathon-only requirements moved into a separate section (§10) |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Wrote the M1 discovery note `docs/discovery.md` (users, process, metrics, scope, risks); first draft exceeded 2 pages and was cut to these sections on review from `PROJECT_REQUIREMENTS.md` | TBD | Reviewed by Yuvraj Singh; "rescued" definition and cost inputs left as TBD, not invented ("rescued" since decided in SD-01) |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Revised two risk mitigations in `docs/discovery.md` (SLA-aware prioritisation, prompt/query caching) | Specified both mitigations | Reviewed by Yuvraj Singh |
| 2026-12-23 | Claude Code (Opus 5.5) | Wrote `ARCHITECTURE.md` from `PROJECT_REQUIREMENTS.md` and `docs/discovery.md`: components, Mermaid diagrams, workflows, data model, integrations, security, reliability, deployment, recommended stack, trade-offs, assumptions, open questions | Supplied the brief and the scope rules for the document | Reviewed by Yuvraj Singh through the council review and his decisions on each point (applied in the 2026-12-24 entry); he re-read and approved the updated document on 2026-12-24; the tech stack (§11) is still a recommendation awaiting his sign-off |
| 2026-12-23 | Claude Code (Opus 5.5) | Ran a council review of the requirements and architecture; ran sandbox experiments (write semantics, validation, feed and rate limit, lost responses, a full shipment crawl, post-write tests) and analysed the sample data files | Asked for the experiments and the crawl; supplied `ndr_events.jsonl` and `sample_conversations.jsonl` | Yuvraj Singh read every review point with its evidence before deciding (next entry) |
| 2026-12-24 | Claude Code (Opus 5.5) | Added the stakeholder-decision rule to `CLAUDE.md`; wrote `STAKEHOLDERS_SIMULATION.md`; applied the review decisions to `PROJECT_REQUIREMENTS.md` and `ARCHITECTURE.md` | Made every decision (rescued definition, refusal flow, PII placeholders, 30-minute scope, STOP → RTO, prepaid handling, no slot change, Telegram channel, bonus scope, and the architecture fixes) | Yuvraj Singh rejected the glossary and the pincode-based opening language, and kept B1 as future scope; then decided the four proposals, set the no-reply waits (reminder after 12 h, handover 12 h later, configurable, 5 min in eval) and ruled out writes after RTO, and confirmed keeping the grader key in memory for the life of the conversation; allowed the opt-out write after RTO (SD-20) |
| 2026-12-24 | Claude Code (Sonnet 5.5) | Revised `ARCHITECTURE.md` after two review concerns: made the `ndr_id` cursor an optimisation backed by a count check, an order check and a rolling background sweep (§6); moved the own-key rate limiter from process memory to PostgreSQL with a shared `Retry-After` block and a single-poller lock (§3, §8, §12); added Q15 | Raised the two concerns | Concerns on this architecture: (1) incremental polling assumes new NDRs always have higher IDs; (2) the token bucket is in memory. Yuvraj Singh re-read the fixes and approved them (2026-12-24) |
| 2026-12-24 | Claude Code (Opus 5.5) | Wrote the high-level design `docs/hld/HLD.md` from `PROJECT_REQUIREMENTS.md` and `ARCHITECTURE.md` (component and process design, conversation and write state machines, data flows, eval/console/Telegram/TMS/LLM contracts, rate-limit and latency budgets, 10x analysis, trade-offs with alternatives); proposed SD-21 to SD-26 in `STAKEHOLDERS_SIMULATION.md` | Ran the `/hld` skill and chose the inputs and the output folder | Pending review by Yuvraj Singh; SD-21 to SD-26 and the ARCHITECTURE.md refinements (HLD §8) are proposals only |
| 2026-12-24 | Claude Code (Opus 5.5) | Applied the accepted HLD refinements R1–R8 to `ARCHITECTURE.md`; recorded SD-21 to SD-26 as decided; rewrote the channel design for WhatsApp Cloud API across `ARCHITECTURE.md`, `docs/hld/HLD.md`, `PROJECT_REQUIREMENTS.md` and `docs/discovery.md`; proposed SD-27 and SD-28 | Accepted the HLD and its refinements, accepted the recommendations for SD-21 to SD-26 except the Telegram part, and changed the channel to WhatsApp (SD-16) | WhatsApp design (templates, 24-hour window, demo allow-list, webhook contract) not yet reviewed by Yuvraj Singh. He then decided SD-27 (opt-in assumed at checkout) and SD-28 (allow-list, with his own number kept in `.env`); the unanswered template and undeliverable-opener parts of SD-27 moved to SD-29 (proposed) |
| 2026-12-24 | Claude Code (Sonnet 5.6) | Added the WhatsApp variables to `.env.example`, described all variables in this README, and guided the Cloud API onboarding | TBD | TBD |
| 2026-12-24 | Claude Code (Opus 5.5) | Wrote the low-level design `docs/lld/` from `docs/hld/HLD.md` (PostgreSQL DDL, Python signatures, algorithms, error tables and test plans for every backend module and the console API); made the customer channel a provider-neutral port; proposed SD-30 and SD-31; marked the §11 stack as chosen and added the channel port to `ARCHITECTURE.md` | Ran the `/lld` skill, chose Python + FastAPI, one file per module and the backend scope, and asked for the channel provider to be swappable (WhatsApp now, Telegram or a chat link later) | Pending review by Yuvraj Singh; SD-30 and SD-31 are proposals only; the HLD gaps the LLD fills (LLD README §9, D1–D11) need his review |
| 2026-12-24 | Claude Code (Opus 5.5) | Revised `docs/lld/` for the owner's decisions: rewrote the customer channel as a web chat (09) and the HTTP API with the customer chat and frontend routes (10), replaced the LLM adapter with DeepSeek and Gemini after checking their docs (06), stored message text unencrypted (01); updated `ARCHITECTURE.md`, `STAKEHOLDERS_SIMULATION.md` (SD-16 changed; SD-23 note; SD-27 to SD-29 no longer apply; SD-30 and SD-31 decided), the HLD status note, `PROJECT_REQUIREMENTS.md`, `docs/discovery.md`, this README and `.env.example` (WhatsApp variables removed) | Dropped WhatsApp for a WhatsApp-style web chat in the same frontend, with sign-in by phone number only; decided SD-30 (each language in its own script, Hinglish in Latin script) and SD-31; chose DeepSeek flash or Gemini; ruled out encrypting message text | Pending review by Yuvraj Singh |
| 2026-12-24 | Claude Code (Opus 5.6) | Checked the LLD against the requirements, gold samples, sandbox logs and the live DeepSeek API; wrote the development plan (`docs/development/`) and `docs/deviations.md`; proposed SD-32 | Ran the `/engineering-executor` skill; chose PostgreSQL 18 and supplied the DeepSeek key in `.env` | Pending review by Yuvraj Singh |
