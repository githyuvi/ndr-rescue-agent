# ndr-rescue-agent

An agent which solves the RTO (return-to-origin) problem for Delhivery by rescuing failed deliveries (NDR). Built for the Accio India AI Open 2026-27 Hackathon.

## Setup

TBD — prerequisites, install, run, test.

```bash
cp .env.example .env   # then fill in real values; never commit .env
```

## Environment variables

See [`.env.example`](.env.example). TBD — describe each variable.

## Test logins

Demo-only accounts with fake credentials.

| Role | Username | Password |
|------|----------|----------|
| TBD  | TBD      | TBD      |

## Feature status

| Feature | Status | Notes |
|---------|--------|-------|
| Requirements doc (`PROJECT_REQUIREMENTS.md`) | ✅ | Drafted; needs checking against the original brief |
| M1 Discovery note (`docs/discovery.md`) | ✅ | Cut to the five required sections after first draft ran past 2 pages; open items marked TBD |
| Architecture (`ARCHITECTURE.md`) | ✅ | Approved by the project owner (2026-12-24). Polling and rate-limiter design revised after two review concerns and the revision approved (2026-12-24); tech stack is a recommendation pending owner sign-off; open questions listed in §14 |
| Stakeholder decisions (`STAKEHOLDERS_SIMULATION.md`) | 🚧 | Simulated stakeholder Q&A (SD-01 to SD-20), all decided; how graders see a reminder (Q13) kept open |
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
