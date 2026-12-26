---
name: pr-create
description: Create a GitHub pull request for the current branch using the gh CLI. Use when the user asks to open, create, or raise a PR. Checks the branch, secrets, README/ARCHITECTURE updates, pushes, and opens the PR with a standard description.
---

# pr-create

Open a pull request for the current branch with `gh`. Follow the steps in order and stop if a check fails.

## 1. Preflight

Run in parallel:

- `gh auth status` — if not authenticated, tell the user to run `! gh auth login` and stop.
- `git branch --show-current`
- `git status --short`
- `gh repo view --json defaultBranchRef -q .defaultBranchRef.name` (the base branch; fall back to `main`)

Rules:

- If the current branch is the base branch, do **not** open a PR. Ask the user for a branch name, create it with `git switch -c <name>`, and continue.
- If there are uncommitted changes, tell the user. Commit only if they ask (see CLAUDE.md §5); otherwise proceed with what is committed.
- If a PR already exists (`gh pr view --json url,state 2>/dev/null`), report its URL and stop instead of creating a duplicate.

## 2. Review what goes in the PR

- `git log <base>..HEAD --oneline` and `git diff <base>...HEAD --stat`
- Read the actual diff (`git diff <base>...HEAD`) so the description reflects every commit, not just the latest.

## 3. Repo-rule checks (CLAUDE.md)

Before pushing, check the diff and report any problem to the user:

- **Secrets**: scan for `key`, `token`, `secret`, `password`, `AKIA`, `BEGIN ... PRIVATE KEY`, long random strings, and tracked `.env`/`*.pem`/`*.key`/`credentials*.json`. If anything looks real, **stop** and tell the user; it must be rotated first.
- **README.md**: updated if the change touches features, config, setup, or logins (feature status table, AI usage log entry).
- **Design documents**: every level the change makes wrong is updated: requirements, ARCHITECTURE.md, `docs/lld/` (CLAUDE.md §3).
- **.env.example**: updated if a new env var was added.

## 4. Push

```bash
git push -u origin "$(git branch --show-current)"
```

Never force-push.

## 5. Create the PR

Title: short, imperative, under 70 characters (e.g. `Add NDR retry scheduler`).

Use a HEREDOC for the body. Default to a **draft** PR only if the user asks.

```bash
gh pr create --base <base> --title "<title>" --body "$(cat <<'EOF'
## Summary
- <what changed and why, 1–3 bullets>

## Changes
- <notable change per area/file>

## Testing
- [ ] <how it was tested / how a reviewer can verify>

## Checklist
- [ ] No secrets or real credentials in the diff
- [ ] README.md updated (feature status, AI usage log) if applicable
- [ ] Requirements, ARCHITECTURE.md and LLD updated where this change makes them wrong
- [ ] `.env.example` updated if env vars were added

🤖 Generated with [Claude Code](https://claude.com/claude-code)
EOF
)"
```

Optional flags, only when the user asks or it is clearly known: `--draft`, `--reviewer <user>`, `--label <label>`, `--assignee @me`.

Do not put personal details (name, email) in the title or body.

## 6. Report

Print the PR URL returned by `gh pr create` and a one-line summary. Never merge the PR.
