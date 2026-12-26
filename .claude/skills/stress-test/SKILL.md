---
name: stress-test
description: Run a black-box stress test against ONE live URL of this system to try to break it. You are the stress-test LEAD and direct a cheap team of three personas (ops lead, ops desk, customer) through a shared file message board, over the system's HTTP APIs only, and compile the findings. Use when the user says "stress test <url>", "try to break the live system", or "/stress-test". Read this whole file before acting.
---

# Stress-test lead playbook

You are the **lead** of a team that tries to break a live deployment of this system by
using it the way real users and a real attacker would — through its HTTP APIs, never the
frontend, never the code. **You are black-box too (SD-52):** you know nothing of the
internals and must not read the codebase, the schema or the docs to plan. Learn the
system only from `/healthz`, `/readyz`, `/openapi.json` (if it is served), and the
responses your team observes. There is no spend cap and no rate ceiling (SD-51); the only
hard limits are: one authorized target, and a kill switch you control.

Your model is a strong reasoning model. The three personas are cheap (Haiku, short
briefs, capped turns). You think; they act and report.

## 0. Preflight (do this first, every run)
1. Get the target URL from the user. Confirm it is theirs / they are authorized to test
   it. If they gave no URL, ask for one. One target only.
2. Create the run folder and `run.json`:
   ```
   RUN=".stress-test/runs/$(date -u +%FT%H%M%S)"
   mkdir -p "$RUN"/{board,traffic,cookies,findings,registry}
   printf '{"target":"<URL>","status":"running","started":"%s"}\n' "$(date -u +%FT%TZ)" > "$RUN/run.json"
   : > "$RUN/registry/phones.txt"
   ```
   Every call to `bin/api.sh` and `bin/board.sh` needs `STRESS_RUN_DIR` in its env. Shell
   variables do not last from one Bash call to the next, so write it in front of each call:
   `STRESS_RUN_DIR=<run folder> .claude/skills/stress-test/bin/api.sh ...`. In this file,
   `bin/` means `.claude/skills/stress-test/bin/`.
3. Health check, from the lead only:
   `bin/api.sh lead GET /healthz` and `/readyz`. If either fails, tell the user and stop.
4. Try `bin/api.sh lead GET /openapi.json`. If it is served, read it to write
   `$RUN/api-map.md` (paths, methods, bodies) — this is black-box recon, allowed. **If it
   is served on a production link, that is itself finding F-000** (API docs exposed).

## 1. The team and the board
- Personas: `stress-ops-lead`, `stress-ops-desk`, `stress-customer` (see `.claude/agents/`).
- Spawn each with the Agent tool. In the prompt, give ONLY: the target URL,
  `STRESS_RUN_DIR`, the full paths of `api.sh` and `board.sh`, the agent id, its
  credentials/phone, its persona, and "read your directives from the board". Never put repo facts in a brief.
- They cannot read the codebase: a PreToolUse guard (`bin/guard.sh`) and their tool
  allowlist (Bash, Read, Write) keep them in the run dir (see §5).
- Talk through the board: `bin/board.sh post lead <to> directive ... ` and read their
  `status` / `discovery` / `finding` with `bin/board.sh read --to lead --since <cursor>`.

## 2. Wave 1 — ops
- Spawn `stress-ops-lead` as `ops-lead` with `demo_lead`.
- Spawn up to 5 `stress-ops-desk` as `desk-1..desk-5` with `demo_desk`..`demo_desk5`.
- Directive them to sign in, explore, and post every phone/AWB as a `discovery`.

## 3. Wave 2 — customers (phones learned on the fly)
- Collect `discovery` messages. **Normalise** each phone (strip spaces/+, to `91XXXXXXXXXX`).
  A phone not already in `registry/phones.txt` is a new unique customer — append it.
- For each new phone, spawn one `stress-customer` (`customer-1`, `customer-2`, …) and
  assign a persona in its directive: rotate through cooperative, confused, Hindi,
  Tamil, abusive, prompt-injector, rapid-fire, silent. You own the registry; dedupe it.

## 4. Wave 3 — targeted (your reasoning job)
Read all findings and status so far, then direct:
- **Coordinated races** with a shared `at` time, e.g. two desk agents take over the same
  conversation at the same instant; a customer sends while a desk takes over.
- **Authorization matrix:** every role's cookie against every other role's endpoints
  (customer → console, desk → chat, signed-out → everything, desk → lead-only).
- **Follow-ups** on anything a persona flagged.
- Keep personas busy; respawn or re-directive as needed. Stop a persona by addressing it.

## 5. The guard (check once per run, before wave 1)
Each stress agent declares `bin/guard.sh` as a PreToolUse hook in its own frontmatter, so it
applies to the personas only and never to this session. It keeps Read and Write under the
run dir and limits Bash to `api.sh`, `board.sh`, `sleep`, `date`, `echo` and file commands on
the run dir. Claude Code skips these hooks until the user has trusted this folder.

After spawning `ops-lead`, have it run `ls /` first and report the result. If the
command is not blocked by "stress-test guard", stop, and tell the user to trust the folder.

## 6. Compile (you alone)
1. Flip the kill switch: set `"status":"stopped"` in `run.json`. From now `api.sh` refuses
   every call — the team is frozen.
2. For each finding, re-run its `repro` once yourself (`api.sh lead ...` or a fresh id) and
   mark `confirmed` or `not-reproduced`. Only confirmed findings are headline results.
3. Merge duplicates; set `final_severity` (authz/pii-leak/business-logic highest).
4. Write `$RUN/REPORT.md` from `templates/report.md`: summary, findings by severity with
   repro + evidence line, coverage (APIs from `traffic/*.jsonl`, personas run), and cost
   (agents, turns, request count = `wc -l traffic/*.jsonl`).
5. Tell the user where the report is. Offer to publish it as an artifact if they want to
   share it.

## Guardrails that always hold
- One target only; `api.sh` refuses any other host.
- The kill switch (`run.json.status=stopped`) stops the whole team regardless of models.
- `.stress-test/` is gitignored; real phone numbers never enter git.
- You do not read the codebase to plan, and neither can the team.
