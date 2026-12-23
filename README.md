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
| Architecture (`ARCHITECTURE.md`) | ✅ | Proposed design; tech stack is a recommendation pending owner sign-off; open questions listed in §14 |
| M2–M6, G1–G2, B1–B3 | ⬜ | See checklist in `PROJECT_REQUIREMENTS.md` §8 |

## AI usage log

| Date | Tool | Used for | What I did myself | Human review |
|------|------|----------|-------------------|--------------|
| 2026-12-22 | Claude Code (Sonnet 5.5) | Scaffolded CLAUDE.md, .gitignore, .env.example, README and ARCHITECTURE skeletons | TBD | Reviewed by repo owner |
| 2026-12-23 | Claude (model TBD) | Drafted `PROJECT_REQUIREMENTS.md` (requirements, API spec, checklist) from the hackathon content | Extracted the hackathon website content and supplied it as input | Reviewed by Yuvraj Singh; see next entry |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Applied review feedback to `PROJECT_REQUIREMENTS.md` | Wrote the review points; will define the cost-metric inputs and "rescued" criteria | Yuvraj Singh removed informal wording and hackathon dates/repo rules from the main body, required names to live in one stakeholder table, supplied the cost-metric definitions, and had hackathon-only requirements moved into a separate section (§10) |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Wrote the M1 discovery note `docs/discovery.md` (users, process, metrics, scope, risks); first draft exceeded 2 pages and was cut to these sections on review from `PROJECT_REQUIREMENTS.md` | TBD | Pending review by Yuvraj Singh; "rescued" definition and cost inputs left as TBD, not invented |
| 2026-12-23 | Claude Code (Sonnet 5.5) | Revised two risk mitigations in `docs/discovery.md` (SLA-aware prioritisation, prompt/query caching) | Specified both mitigations | Reviewed by Yuvraj Singh |
| 2026-12-23 | Claude Code (Opus 5.5) | Wrote `ARCHITECTURE.md` from `PROJECT_REQUIREMENTS.md` and `docs/discovery.md`: components, Mermaid diagrams, workflows, data model, integrations, security, reliability, deployment, recommended stack, trade-offs, assumptions, open questions | Supplied the brief and the scope rules for the document | Pending review by Yuvraj Singh; stack is a recommendation, unknowns left as open questions rather than invented |
