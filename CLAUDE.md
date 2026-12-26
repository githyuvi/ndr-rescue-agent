# CLAUDE.md — rules for working in ndr-rescue-agent

These rules apply to every change. Rules for one kind of file are in `.claude/rules/` and load when that file is read or edited with the Read, Edit or Write tool. Before changing such a file with a shell command or script, read its rule file first.

## 1. No secrets in the repo or its history

- Never write a real key, token, password, private key, connection string with credentials or any other real credential into a tracked file, commit message, fixture, test, log, screenshot or doc.
- Config comes from environment variables only. Real values live in `.env` (gitignored).
- `.env.example` holds placeholders only and is the single source of truth for which variables exist. Add a new variable there in the same change, with a comment.
- Never commit `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, service-account or `credentials*.json` files.
- Before every commit, inspect `git diff --cached` for secret-looking strings (`key`, `token`, `secret`, `password`, `AKIA`, `BEGIN ... PRIVATE KEY`, long random strings). If anything looks real, stop and tell the user.
- If a secret is found in history, stop, tell the user, and say it must be rotated first.
- Demo logins must be fake and labelled demo-only. Never reuse a real password.

## 2. Update these in the same change

| When this changes | Update | Rule file |
|---|---|---|
| Feature, config, setup or login | `README.md` | `readme.md` |
| Component, schema or key design decision | `ARCHITECTURE.md` | `design-docs.md` |
| Module detail | `docs/lld/` | `design-docs.md` |
| Business rule or policy | `STAKEHOLDERS_SIMULATION.md`, then `PROJECT_REQUIREMENTS.md` | `stakeholder-decisions.md` |
| Any meaningful activity | `AI_USAGE_LOG.md` and its row in `README.md` | `ai-usage-log.md` |

## 3. Check the higher levels before a code or LLD change

The levels are requirements → architecture → LLD → code.

- **Before editing**, search the levels above for what they say about the behaviour you are changing.
- **The fix matches the documents, or none mentions it:** change the code only.
- **The fix makes a document wrong:** update every level that states it, in the same change.
- **The fix changes a business rule:** get the user's decision first (§4).
- **At the end**, say which documents were updated, or that none needed it.

If code and documents already disagree, no level wins automatically:

- A Decided SD entry settles a business rule.
- Otherwise use git history, tests and `docs/deviations.md` to find which side is current, and correct the outdated one. If that is not clear, ask the user.
- Never undo working code only because a document says otherwise.

## 4. Business decisions belong to the user

There are no real stakeholders in this hackathon. `STAKEHOLDERS_SIMULATION.md` stands in for them, and the user acts as the stakeholder.

- Record any question of scope, policy, metric definition or customer-facing behaviour there. Don't decide it silently in code or docs.
- Claude may propose. Only the user can mark an entry Decided. Never record a decision the user didn't make.
- Docs and code that depend on a decision cite its ID (e.g. "see SD-03").

## 5. General

- Commit only when the user asks. Keep commits small, with clear messages.
- Never force-push, rewrite history or delete branches without explicit approval.
- Prefer editing existing files over creating new ones. Don't add features beyond what was asked.
- Do not invent facts about the stack, APIs or credentials. Ask, or mark "TBD".
- Keep this file under 200 lines. A rule for one kind of file goes in `.claude/rules/` with `paths`, and only its trigger stays here.
