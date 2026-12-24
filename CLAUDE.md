# CLAUDE.md — rules for working in ndr-rescue-agent

These rules apply to every change Claude makes in this repo.

## 1. No secrets in the repo or its history

- Never write API keys, tokens, passwords, private keys, connection strings with credentials, or any real credential into a tracked file, commit message, fixture, test, log, screenshot or doc.
- Config comes from environment variables only. Real values live in `.env` (gitignored). `.env.example` holds placeholders only and is the single source of truth for which variables exist.
- Never commit: `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, service-account or `credentials*.json` files.
- Before every commit, inspect `git diff --cached` for secret-looking strings (`key`, `token`, `secret`, `password`, `AKIA`, `BEGIN ... PRIVATE KEY`, long random strings). If anything looks real, stop and tell the user.
- If a secret is ever found in history: stop, tell the user, and say it must be rotated first. Rewriting history or force-pushing needs the user's explicit approval.
- When adding a new env var, add it to `.env.example` in the same change, with a comment and a placeholder value.
- Test/demo logins must be fake and clearly labelled as demo-only. Never reuse a real password.

## 2. README.md must always contain

- **Setup**: prerequisites, install, `cp .env.example .env`, run, test.
- **`.env.example`**: link to it and describe each variable.
- **Test logins**: demo-only accounts (role, username, fake password).
- **Feature status**: table of feature / status (✅ done, 🚧 in progress, ⬜ planned) / notes.
- **AI usage log**: the summary table (see §6).

Update the README in the same change as any feature, config, setup or login change. Do not remove sections; mark them "TBD" instead.

## 3. ARCHITECTURE.md must always contain

- **Diagram**: Mermaid system diagram of components and data flow.
- **Data model**: entities, key fields and relationships (Mermaid ER or table).
- **Trade-offs**: table of decision / chosen / alternatives / why.

Update it in the same change whenever components, schema or a key design decision changes. Keep it accurate; mark unknowns as "TBD" rather than guessing.

## 4. Stakeholder decisions go in STAKEHOLDERS_SIMULATION.md

This is a hackathon, so there are no real stakeholders (client, project owner, Ops Head) to ask. `STAKEHOLDERS_SIMULATION.md` stands in for those conversations.

- Whenever something needs a business or stakeholder decision (scope, policy, metric definitions, customer-facing behaviour, anything marked "TBD: owner" or "to be confirmed"), record it there. Don't decide it silently in code or docs.
- Technical choices stay in ARCHITECTURE.md (trade-offs table). Only decisions a stakeholder would own go in STAKEHOLDERS_SIMULATION.md.
- Each entry has: ID (`SD-01`, `SD-02`, …), date, stakeholder role, question, context and evidence, options, recommendation, decision, status, and where it is applied.
- Status is one of: **Open** (question only), **Proposed** (Claude's recommendation, not yet accepted), **Decided** (the user, acting as the stakeholder, accepted, changed or rejected it).
- Claude may propose, but only the user can mark an entry Decided. Never record a decision the user didn't make.
- Docs and code that depend on a decision cite its ID (e.g. "see SD-03"). When a decision changes, update every place that cites it in the same change.

## 5. General

- Commit only when the user asks. Keep commits small, with clear messages.
- Never force-push, rewrite history or delete branches without explicit approval.
- Prefer editing existing files over creating new ones. Don't add features beyond what was asked.
- Do not invent facts about the stack, APIs or credentials; ask or mark TBD.

## 6. AI Usage Documentation

- Record every meaningful activity in `AI_USAGE_LOG.md` (detail) and the README "AI usage log" table (one line), in the same change as the work. Follow the pattern of the existing entries.
- First check whether the work continues an existing entry: if so, update that entry and its row; if not, add the next `ACT-NNN`.
- Record the model actually used. Never invent human involvement, decisions, reviews or approvals; write `TBD` if unknown. A merge or commit request is not approval.
