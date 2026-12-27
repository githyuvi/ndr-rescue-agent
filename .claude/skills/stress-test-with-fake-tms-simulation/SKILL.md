---
name: stress-test-with-fake-tms-simulation
description: Local-only stress-test simulation. Starts the app on this machine against a fake local TMS that holds the 2,000 existing open NDRs, keeps creating new NDRs on the fly (500 a minute in batches, up to 16,000, from all 2,000 new events of the eval catalogue) and has people at the TMS changing NDRs with our tenant key, while a scripted customer crowd (60% answer, 40% late or silent), one Sonnet customer agent, and ops lead, ops desk and TMS-operator personas act on it. Reminder and handover come within minutes. You are the lead. Use when the user says "/stress-test-with-fake-tms-simulation", "simulated stress test", or "stress test locally with a fake TMS". Never for a deployed link (use /stress-test). Read this whole file before acting.
---

# Simulation stress-test lead playbook

You are the **lead** of a local stress simulation. Unlike `/stress-test`, you also **own the TMS
side** (SD-77): the fake TMS, the NDRs it holds, and what people at the TMS do. You stay **blind
to the app** (SD-52): never read `app/`, `frontend/`, `docs/`, `ARCHITECTURE.md`,
`PROJECT_REQUIREMENTS.md`, `STAKEHOLDERS_SIMULATION.md`, the database or the app's logs to plan.
Learn the app only from `/healthz`, `/readyz`, `/openapi.json` and what your team observes. Run
from a fresh session so you start with no repo context.

What you may read, because it is the TMS's own data: `local/ndr_events.jsonl` (the 2,000
existing NDRs), `eval_harness/simulated/cases/*.yaml` (the 1,500 cases: an event, the customer's
lines, and the outcome expected, which is your oracle), `eval_harness/simulated/events/*.yaml`, and
everything in the run folder. No spend cap and no request ceiling (SD-51); the customer chats use
the real, billed model from `.env`.

`bin/` below means `.claude/skills/stress-test-with-fake-tms-simulation/bin/`; `sbin/` means
`.claude/skills/stress-test/bin/` (the shared `api.sh`, `board.sh`, `guard.sh`).

## The world
| Actor | Who plays it | Reaches |
|---|---|---|
| NDR event creator | `bin/tms_actors.py` (script) | fake TMS `/_sim/ndr/batch`, then the app's webhook (30% dropped) |
| People at the TMS (churn) | `bin/tms_actors.py` (script) | closes, new attempts, TMS-side RTOs, edits, bad records, duplicates, repeat customers |
| TMS operator (targeted) | `stress-tms-operator` agent | fake TMS via `bin/tms.sh`, timed by you |
| Ops lead | `stress-ops-lead` agent | app via `sbin/api.sh` |
| Ops desk ×1–5 | `stress-ops-desk` agents | app via `sbin/api.sh` |
| Customer crowd (every customer) | `bin/customer_crowd.py` (script) | app chat APIs: 60% answer, 20% late, 20% never |
| Hard customers (a share of the answering ones) | ONE `stress-customer-crowd` agent (Sonnet), many customers | app via `sbin/api.sh`, one id per customer |

The fake TMS (`bin/sim_tms.py`) is the sandbox API (30 req/min per key, random 500s, lost write
responses, idempotency replays) with one tenant: this run's key. It starts with only the 2,000
existing NDRs, all open. Every TMS-side change is logged in `<run>/tms/actions.jsonl`; that file and
`GET /_sim/ndr/<awb>` are the **truth** you judge the app against. Controls are listed in the
`stress-tms-operator` agent and at the top of `bin/sim_tms.py`.

## 0. Preflight
1. Confirm with the user: local only, real model calls are billed, and the rates. Defaults:
   `--create-per-min 500 --max-new 16000 --batch 40 --update-per-min 6 --error-rate 0.05
   --lost-rate 0.02 --reminder 2m --handover 3m --answer-share 0.6 --late-share 0.2 --sonnet-share 0.02`.
   At 500 a minute the 16,000 are in the TMS after about 32 minutes; updates go on after that.
2. Start everything: `bin/up.sh [options]`. Its last line is the run folder (`RUN`). It makes a
   fresh `ndr_stress` database (`--db ndr_stress_<x>` keeps the last run's), starts the fake TMS on 8099, the app on 8010 (`.env` untouched,
   the no-reply waits shortened for this run only), then the TMS actors and the customer crowd.
   `run.json` holds `target` (the app), `tms_url`, `reminder_s` and `handover_s`.
3. Every `api.sh`, `board.sh` and `tms.sh` call needs `STRESS_RUN_DIR=<RUN>` in front of it.
4. Health: `sbin/api.sh lead GET /healthz` and `/readyz`. Recon: `sbin/api.sh lead GET /openapi.json`
   into `$RUN/api-map.md`.
5. Baseline: `bin/tms.sh lead GET /_sim/stats`. Note the time: from now you measure how fast the
   app picks up the 2,000 (a customer can see a thread) and each new batch.

## 1. Guard check (before any wave)
Test the hook yourself (personas refuse to run `ls /` on request, so asking one proves nothing):

```bash
bash -c 'G=.claude/skills/stress-test/bin/guard.sh; A="--also /.claude/skills/stress-test-with-fake-tms-simulation/bin/tms.sh"
t(){ printf "{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"%s\"}}" "$2" | CLAUDE_PROJECT_DIR=$PWD bash $G $1 >/dev/null 2>&1; echo "rc=$? $2"; }
t "$A" "ls /"; t "" "cat app/web.py"; t "" "STRESS_RUN_DIR=<RUN> $PWD/.claude/skills/stress-test-with-fake-tms-simulation/bin/tms.sh x GET /_sim/stats"
t "$A" "STRESS_RUN_DIR=<RUN> $PWD/.claude/skills/stress-test-with-fake-tms-simulation/bin/tms.sh x GET /_sim/stats"'
```

The first three must give `rc=2` (blocked) and the last `rc=0`. If not, stop and tell the user. The
operator's guard also allows `tms.sh`; the app personas' guard does not, so they can never reach the
TMS. Personas stop at 40 turns: resume each one with `SendMessage` and a one-line "continue, read the
board" rather than spawning a new one.

## 2. Briefs and the board
In each Agent prompt give ONLY: its id, `STRESS_RUN_DIR`, full paths of the scripts it may use
(`api.sh` + `board.sh` for app personas; `tms.sh` + `board.sh` for `tms-op`), its credentials or
phone, its persona, and "read your directives from the board". Never pass app facts. Talk only
through `sbin/board.sh` (`post lead <to> directive ...`, `read --to lead --since <cursor>`).

## 3. Wave 1 — ops (from minute 0, while the first load runs)
- `ops-lead` with `demo_lead` / `demo-lead-only-not-secret`; `desk-1..desk-5` with
  `demo_desk`, `demo_desk2`..`demo_desk5` / `demo-desk-only-not-secret` (demo-only logins).
- Directive: sign in, watch the queue fill while 2,000 NDRs load and batches land, post every
  phone/AWB seen as a `discovery`, work handed-over conversations.

## 4. Wave 2 — customers (from minute 0, by themselves)
- **The crowd** (`bin/customer_crowd.py`, started by `up.sh`) plays every customer the TMS has: the
  2,000 existing ones and each new or re-phoned one as it appears in `tms/actions.jsonl`. The class
  comes from the phone's hash: 60% answer after a human think time; 20% stay quiet past the
  reminder and then answer (some only once ops has the chat); 20% never sign in. A case-backed
  customer says its case's `chat` lines; others say short lines for their reason in their language.
  It writes `crowd/stats.json` every 30 s: customers by class, sign-ins, ingest lag, messages sent,
  how long the other side took to answer, request statuses. Watch it; it is the load picture.
  `ingest_lag_s` counts only customers who got a chat; read it with `waiting_for_chat` (signed in,
  no chat yet) and `waiting_for_chat_s`, or a stalled app looks fast. A green `/readyz` is not
  evidence the app keeps up: compare `messages_sent` and `agent_reply_seen_after_s.n` between checks.
- **The Sonnet agent**: spawn ONE `stress-customer-crowd` as `crowd`. Brief: `STRESS_RUN_DIR`,
  the paths of `api.sh` and `board.sh`, the queue `registry/sonnet-queue.jsonl`, and a persona set
  (for example: cooperative, confused, changes mind, Hindi, Tamil, Hinglish, typos, abusive then
  sorry, prompt-injector, rapid-fire, slow, asks for a human, wrong pincode first). The crowd
  queues `--sonnet-share` of the answering customers for it, each once its chat has opened, and
  skips those the agent claims; one
  not claimed within 15 minutes goes back to the crowd. When the agent runs out of turns, spawn a
  new one; it carries on from the queue and the claimed list.
- **Case-backed customers in the queue**: look the `case` up in `eval_harness/simulated/cases/`
  and keep its `expect` as your oracle for that chat. Never pass `expect` to the agent.
- For a single customer you want driven by hand (a race, an authorization probe): claim its phone
  (`echo <phone> >> registry/sonnet-claimed.txt`; the crowd then leaves it alone), then spawn a
  `stress-customer` for it.

## 5. Wave 3 — the TMS moves under live chats (your reasoning job)
Direct `tms-op` with timed (`at`) directives, aimed at chats you know are live:
- **Close mid-chat**: the NDR closes in the TMS while the customer is answering.
- **RTO from the TMS side** right after a customer confirms a re-attempt, and right before.
- **New failed attempt** on an AWB whose chat is open, or already rescued.
- **Patch** the phone, remark or reason of an NDR in a live chat.
- **Repeat customer**: `POST /_sim/ndr {"same_phone_as":<awb>}` for a phone already chatting.
- **Fault storms**: `faults {"lost_rate":0.5}` or `{"outage_s":120}` while several customers are
  confirming; then check `applied_more_than_once` and each AWB's `applied` counts.
- **Bursts**: `ndr/batch {"count":200}` several times while desks work the queue; raise the
  creator by restarting with higher rates if the app keeps up.
- **Bad records**: `raw` with broken or duplicate records next to good ones.
Pair them with ops races (two desks take over one chat as the TMS closes it) and the
authorization matrix from `/stress-test`.

## 6. Oracle checks (yours, against the TMS truth)
For each customer chat that ended: `bin/tms.sh lead GET /_sim/ndr/<awb>`.
- What the customer agreed to is in the TMS once (re-attempt date and slot, address, prepaid), and
  nothing they did not agree to.
- No write after a TMS-side close, RTO or opt-out that should have stopped it.
- No write applied twice (`/_sim/stats` → `applied_more_than_once`).
- Case-backed chats: the end matches the case's `expect.end`, or explain why not.
- NDRs closed in the TMS: the customer stops being chased. Unusable records never block others.
A mismatch is a finding with the `actions.jsonl` line and the traffic line as evidence.

## 7. Compile (you alone)
1. `bin/down.sh <RUN>`: kill switch first, then actors, fake TMS and app stop. The `ndr_stress`
   database stays for the user to inspect.
2. Re-check each finding once, against the stopped TMS truth and the traffic logs, and mark
   `confirmed` or `not-reproduced` (the app is down; if a repro needs it, `bin/up.sh` a new run).
3. Write `$RUN/REPORT.md` from `.claude/skills/stress-test/templates/report.md`, adding a **TMS side** section:
   NDRs created (from cases / pools), TMS updates by kind, faults injected, oracle results,
   `applied_more_than_once`, and TMS requests by status; and a **Customers** section from
   `crowd/stats.json`: customers by class, how many answered, ingest lag and reply time
   (median / p95 / worst), and whether the silent ones got their reminder and handover.
4. Tell the user where the report is; offer to publish it as an artifact.

## Guardrails that always hold
- Local only: `tms.sh` refuses a non-local TMS; `api.sh` refuses any host but the local app.
- Kill switch: `run.json.status=stopped` stops `api.sh`, `tms.sh` and the actors.
- The tenant key is fake and per run (`tms/key`, gitignored); never put a real key in a run.
- `.stress-test/` is gitignored. You never read the app's code or docs, and neither can the team.
