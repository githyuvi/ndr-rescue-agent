# HLD: Dellivery NDR Rescue Agent

**Status:** Reviewed and approved by the project owner (2026-12-25). Reconciled with the code on 2026-12-25: the code is the source of truth, and this HLD describes the system as built. Earlier history: accepted on 2026-12-24 with a Telegram, then a WhatsApp channel; the project owner then replaced the channel with a WhatsApp-style web chat (SD-16), chose the stack (ARCHITECTURE.md §11) and one integrated model with USD costs (SD-49). Those changes are folded in here.
**Inputs:** [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md) (M1–M6, G1–G2, B1–B3, §10), [`ARCHITECTURE.md`](../../ARCHITECTURE.md), [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md), and the sandbox experiment logs (kept locally, not committed).
**Detail:** the low-level design ([`docs/lld/`](../lld/README.md)) has the schema, signatures and algorithms of every module.

**How this relates to ARCHITECTURE.md.** The architecture sets the structure and the key decisions. This HLD adds:
- where each module runs;
- the conversation and write state machines;
- data flow with the input and output of every stage;
- the interface contracts;
- non-functional targets with budgets;
- a 10x analysis of the critical paths.

**Stack.** Python 3.12 and FastAPI, PostgreSQL 18 (advisory locks, `FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`), a React frontend, and DeepSeek `deepseek-flash` as the LLM. The project owner chose it on 2026-12-24 (ARCHITECTURE.md §11).

**Evidence labels.** These mark where each claim comes from:
- **[Req]** the requirements
- **[SD-xx]** a stakeholder decision
- **[Arch]** the architecture
- **[Obs]** seen in the sandbox, with the sample size when it was small
- **[Derived]** computed from the data files

Every stakeholder question raised by this design (SD-21 to SD-50) is decided; see `STAKEHOLDERS_SIMULATION.md`. What remains open is in §7.

---

## 1. Overview

The NDR Rescue service picks up failed cash-on-delivery attempts (NDRs) from the Dellivery TMS. It reaches the customer in a web chat, in their language and script, and works out one fix: a new slot, a corrected address, a switch to prepaid, or a cancellation the customer has confirmed. It writes that outcome back to the TMS exactly once and records every step on a per-shipment timeline. The NDR desk gets a live console with filters, conversation views, human takeover and the cost and rescue metrics from requirements §2.1. The goal is to bring pilot RTO from 31% to under 24%, at an effective cost of $0.111 or less per rescue [Req, SD-49].

The design has three properties that everything else follows from:
1. **Code decides and the LLM interprets.** A table-driven state machine owns every decision about writes. The LLM only maps a masked customer message to a schema-checked intent [Arch].
2. **Every TMS effect is durable and idempotent.** Writes go through an outbox ledger with a key derived from the action and its payload, retries, and reconciliation by reading shipment state. The TMS is flaky, rate-limited to 30 req/min/key, and sometimes loses the response to a write that succeeded [Req, Arch].
3. **One code path for graded and live traffic.** The eval hooks run the same `TurnService` that serves web chat customers, only synchronously. A passing grade therefore says something about the live system.

The service is one deployable: a web process and a worker process over one PostgreSQL database [Arch]. The binding constraint is the TMS rate limit, not compute. At 10x volume the rolling feed sweep is the first thing to break (§5.3).

---

## 2. Component Architecture

### 2.1 Component and process diagram

```mermaid
flowchart LR
  subgraph PEOPLE["People and test clients"]
    CUST["Customer<br/>(web chat in the browser)"]
    DESK["Desk and Ops Head<br/>(console in the browser)"]
    GRD["Graders and<br/>eval harness"]
  end

  subgraph EXT["External services"]
    TMS["Dellivery TMS"]
    LLM["Hosted LLM<br/>(DeepSeek)"]
  end

  subgraph WEB["Web process"]
    HTTP["HTTP edge<br/>console API + auth, chat API + sign-in,<br/>SSE hubs, TMS webhook,<br/>eval hooks (env flag), frontend"]
    EVK["Eval key store<br/>(memory, sealed copy in DB)"]
    MON["Worker monitor"]
  end

  subgraph WRK["Worker process"]
    POLL["Poller + rolling sweep<br/>(one at a time, advisory lock)"]
    JOBS["Job runner<br/>first contact, inbound turns,<br/>timers, sends, write retries"]
    MAINT["Maintenance<br/>recovery, clean-up"]
  end

  subgraph CORE["Domain core (same code, loaded by both processes)"]
    TURN["TurnService<br/>orchestrator + flow tables"]
    UND["Understanding<br/>script detection, code rules,<br/>PII masker"]
    GW["LLM gateway<br/>accepts MaskedText only"]
    RULES["Domain rules<br/>dates and slots, address parser,<br/>pincode check, brand config"]
    COMP["Reply composer<br/>templates + guardrail"]
    GATE["Outbound gate<br/>opt-out, takeover, one reminder,<br/>channel capabilities"]
    CHAN["Channel providers<br/>webchat, eval"]
    WB["Write-back<br/>ledger, outbox, reconcile"]
    TC["TMS client<br/>limiter, retry, pagination"]
    REC["Recorder<br/>timeline, cost, alerts, NOTIFY"]
  end

  DB[("PostgreSQL")]

  CUST <-->|"HTTPS + SSE"| HTTP
  DESK <-->|"HTTPS + SSE"| HTTP
  GRD -->|"/api/eval/*"| HTTP
  TMS -.->|ndr.created hint| HTTP
  HTTP -->|eval turn, desk action, inline| TURN
  HTTP -->|store inbound, enqueue job| DB
  EVK -.->|grader key| TC
  JOBS --> TURN
  JOBS <--> DB
  POLL --> TC
  POLL --> DB
  MAINT --> DB
  TURN --> UND
  UND --> GW
  GW --> LLM
  TURN --> RULES
  RULES --> TC
  TURN --> WB
  WB --> TC
  TC --> TMS
  TURN --> COMP --> GATE --> CHAN
  CHAN -->|"chat_events NOTIFY"| DB
  CHAN -->|eval replies| HTTP
  TURN --> REC
  WB --> REC
  REC --> DB
  DB -->|"LISTEN/NOTIFY (ids only)"| HTTP
  MON --> DB
```

The components and their responsibilities are those in ARCHITECTURE.md §3. This HLD adds three things. `TurnService` is the single entry point of the orchestrator. The *Recorder* is the one writer of the timeline, the cost records, the alerts and the change notifications. The *eval* channel provider collects replies for the synchronous eval response.

### 2.2 Invariants

Each invariant below names one component as the only path to something. This keeps the safety rules in a few places that can be tested.

| # | Invariant | Enforced by |
|---|---|---|
| I1 | Only the **TMS client** sends requests to the TMS, and every request passes the rate limiter. | Import rule: only `app.tms` (and the LLM completion modules) import the HTTP library. |
| I2 | Only the **LLM gateway** calls the LLM, and it accepts only a `MaskedText` value, which only the PII masker can create. | Import rules plus the type, and a PII canary test that seeds fake PII and scans prompts, logs, the timeline and events (§5). |
| I3 | Only the **outbound gate** calls a channel provider. At send time it reads the current opt-out and takeover state from the database, in the transaction that sends, not a copy taken when the turn started. | Import rule on the channel registry. The locking transaction closes the STOP and takeover races (T3). |
| I4 | Only **TurnService** changes a conversation's state, and only while it holds that conversation's lease. Every commit checks the lease's fencing token. | Lease with fencing token (T2). Review and tests. |
| I5 | Only **Write-back** creates outbox rows or calls TMS write methods. Each request passes the ledger rules (§3.4). | Import rule on the write repository, a database unique index (§3.4), review. |
| I6 | The **timeline** is append-only and holds masked details only. | A database trigger refuses updates and deletes. Details are type-checked: codes, numbers and `MaskedText` only. |
| I7 | LLM output is **data, never a command**. Dates, pincodes, writes and promises are decided by code from validated fields. | Schema validation in the gateway (§4.8). The schema has no free-text field. |
| I8 | **Logs are deny-by-default.** Only allow-listed fields are written. Message text is never logged. | Structured logger with a field allow-list. A redaction filter backs it up [Arch §5.3]. |

### 2.3 Process placement

| Module | Web process | Worker process | Notes |
|---|---|---|---|
| HTTP edge, auth, SSE hubs, frontend | ✔ | | |
| Eval key store | ✔ | | Memory, with a sealed copy in PostgreSQL (DEV-032). Eval hooks need **one web process** or sticky routing (T18). |
| TurnService and domain core | ✔ eval turns, desk actions | ✔ web chat turns, first contact, timers, STOP plans | Same code. Placement depends only on who calls it. |
| Poller and rolling sweep | | ✔ | A PostgreSQL advisory lock keeps it to one poller [Arch]. Runs only when `TMS_API_KEY` is set. |
| Job runner | | ✔ | 8 slots, `FOR UPDATE SKIP LOCKED`. Woken by `NOTIFY job_ready`, with a 1-second fallback poll. |
| Maintenance | | ✔ | Once at start, then every 10 min: write recovery, unsent messages, clean-up. |
| Write-back | ✔ inline in turns | ✔ inline in turns, plus background retries | Inline first, outbox as the durable record (T5). |
| Heartbeat | ✔ | ✔ | Each process updates `process_heartbeat` every 15 s. |
| Worker monitor | ✔ | | Raises `worker_stale` when the worker's heartbeat is older than 60 s (§5). |

### 2.4 Conversation state machine (shared skeleton)

Each reason-code flow (§2.5) fills in the same skeleton. Interrupts can happen in any open state.

```mermaid
stateDiagram-v2
  [*] --> NEW: NDR stored, or eval start
  NEW --> OPENED: opener posted
  NEW --> CLOSED: contact already opted out
  OPENED --> COLLECTING: reply
  OPENED --> CONFIRMING: reply, all details valid
  OPENED --> REMINDED: no reply after reminder delay
  REMINDED --> COLLECTING: reply
  REMINDED --> CONFIRMING: reply, all details valid
  REMINDED --> HANDED_OVER: no reply after handover delay
  COLLECTING --> COLLECTING: missing or invalid, ask again
  COLLECTING --> CONFIRMING: all details valid
  COLLECTING --> HANDED_OVER: tries used up, SD-22
  CONFIRMING --> WRITING: customer says yes
  CONFIRMING --> COLLECTING: customer corrects or says no
  WRITING --> CLOSED: write confirmed or reconciled
  WRITING --> COLLECTING: TMS rejected the value, ask again
  WRITING --> HANDED_OVER: write unresolved or failed
  HANDED_OVER --> COLLECTING: late reply, SD-22
  HANDED_OVER --> CLOSED: desk marks it resolved
  OPENED --> STOPPING: STOP (from any open state)
  STOPPING --> CLOSED: opt-out written
  CLOSED --> [*]
```

`STOPPING` is the state between STOP and the end of the STOP write plan (§3.6). Any open state can move to `STOPPING` on STOP, to `CLOSED` on abuse or when the NDR closes in the TMS, and to `HANDED_OVER` on a callback request.

**Interrupts, in precedence order.** The first match wins:

| # | Interrupt | Detected by | Result |
|---|---|---|---|
| 1 | **STOP** | Code: the exact word (in English, Hindi or Tamil script), or a message made only of opt-out phrases and politeness. The LLM is the backup [Arch, DEV-005]. | Suppression on at once. Write plan from §3.6. One confirmation, then outcome `opted_out`. |
| 2 | **Abuse** | Code: keyword list per language. The LLM is the backup [Arch]. | Polite close with the ops contact (SD-22), no write. Outcome `abuse_closed`. Flagged in the console. After a booking, or while a write is being made, only flagged (SD-42). |
| 3 | **Callback request** ("don't message me, call me") | Code: a message made only of opt-out and "call me" phrases. The LLM is the backup. | Handover to the desk with reason `callback_request`. Never an opt-out (SD-34). |
| 4 | **Cancel or "not ordered"** | LLM intent, or the address-flow lexicon | Confirm the cancellation, then write RTO [SD-04]. |
| 5 | **Discount or refund ask** | LLM intent, or the address-flow lexicon | Decline. Offer a re-attempt or a return. No promise. |
| 6 | **Change after booking** | LLM intent, in a closed state after a rescue | The booking stands. `needs_ops(change_request)` [SD-13]. After a booked re-attempt, a prepaid switch is still made by the agent, confirmed first; the outcome stays `rescued_reattempt` [SD-54]. |
| 7 | **Off-topic** | LLM intent | Steer back to the delivery, then ask the current question again. |
| 8 | **NDR closed in the TMS** | Ingestion or the sweep | Outcome `closed_in_tms`. No write [Arch §4.4]. |

**Mode.** The `agent` / `human` mode is separate from state. In `human` mode, inbound messages are stored and shown to the desk. No agent reply is composed, and every agent send is blocked at the gate (I3). A STOP still runs (SD-32): its confirmation is a `system` message that the gate lets through.

**Terminal outcomes**, which feed the metrics in §4.4:
- `rescued_reattempt`, `rescued_address`, `rescued_prepaid` [SD-01, SD-02]
- `rto`, `opted_out`, `abuse_closed`, `closed_in_tms`
- `handed_over`, with a reason: `no_reply`, `tries_exhausted`, `write_unresolved`, `change_request`, `no_allowed_action`, `callback_request`

### 2.5 Flow table

| Flow | Used for | Details collected | Checked in code | Confirm-back shows | TMS write | Outcome |
|---|---|---|---|---|---|---|
| **Reschedule** | `CUSTOMER_NOT_REACHABLE`, `FUTURE_DELIVERY_REQUESTED`, and any reason whose fix the brand does not allow | day expression, slot | Date resolves to today … +3 days IST, not Sunday, slot one of 3, today's slot not passed (§4.9) | Weekday and date, slot | `reattempt` | `rescued_reattempt` |
| **Address** | `ADDRESS_ISSUE` | line1, landmark, pincode. City is carried from the NDR unless the customer names one (T20). | Pincode format, then serviceability (B2) | Full address | `address` (no re-attempt write after it [SD-11]) | `rescued_address` |
| **Prepaid** | `COD_NOT_READY` | acceptance | Brand allows prepaid and the order is COD (G2) | "Switch to online payment. The link comes from Dellivery." | `payment-mode` (no re-attempt write after it [SD-10]) | `rescued_prepaid` |
| **Refusal** | `CUSTOMER_REFUSED` | reason, then the fix that fits | As the chosen fix | As the chosen fix | That fix's write, or `rto` | As the chosen fix, or `rto` [SD-04] |
| **Cancel** | "Not ordered", or any flow heading to RTO | explicit cancellation | — | "Cancel and return the order?" | `rto` | `rto` [SD-04] |
| **Fallback** | Main fix declined | — | Allowed actions | — | — | Next allowed fix. Cancel is always the last option, then a handover (SD-22). |

The courier remark gives a refusal hint: "Customer says not ordered" (130 in the data) or "Refused at door" (136) [Derived]. The customer's reply decides the path in the refusal flow.

### 2.6 Write action lifecycle

```mermaid
stateDiagram-v2
  [*] --> pending: confirmed outcome, ledger allows
  pending --> sent: attempt n, same key
  sent --> confirmed: 2xx, or a replay of the stored response
  sent --> rejected: 409 or 422, a definite no
  sent --> sent: 5xx, timeout or 429, retry with the same key
  sent --> reconciled: shipment read shows the change
  sent --> pending: retries used up, change not seen, retry later
  pending --> rejected: an RTO came first (AFTER_RTO)
  pending --> failed: retry schedule used up, ops queue
  confirmed --> [*]
  reconciled --> [*]
  rejected --> [*]
  failed --> [*]
```

`rejected` is a definite "not applied" (a 409 or 422 such as `BAD_DATE` or `NOT_SERVICEABLE`, or `AFTER_RTO` from our own check). The conversation is then free to ask again and send a corrected write, which has a different payload and so a different key (T6).

---

## 3. Data Flow

Each table lists stage by stage what goes in, what is done, what comes out or is stored, and what happens on failure.

### 3.1 F1: NDR ingestion to first contact

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Poll tick (worker, every 60 s, sooner after a webhook hint, at most every 5 s) | Poll state: cursor, baseline time | Hold the poller advisory lock. Read the pages from one page before the cursor's page onwards, in class **P1** (§4.11). Walk back further if the cursor item has moved back. | NDR pages | 5xx: retried in the client, then the tick is abandoned. 429: shared `Retry-After` block. Lock held elsewhere: retry the lock every 15 s. |
| 2 | Feed checks | Page `total`, ids | Count check, order check, id-pattern check [Arch §6], on cursor and sweep pages | Possibly a forced full sweep (class P2) and a console alert | — |
| 3 | Store | NDR items | Insert by (`tenant_ref`, `ndr_id`); a known NDR only gets `last_seen_open_at`. Encrypt name, phone and address. Deadline = `attempted_at` + 30 min. `is_new` = first seen after the baseline sweep finished (T14) [SD-06]. | `ndr_event` row, timeline `NDR_INGESTED` | The transaction rolls back and the page is read again. Dedupe makes that safe. A phone number that cannot be used: the NDR is skipped. |
| 4 | Plan contact | New rows | In the same transaction: a conversation in `NEW` and a `first_contact` job. New NDRs go first, then by deadline [Arch §4.1]. | Conversation and job | — |
| 5 | First-contact job | Conversation, NDR, brand config | A contact that has opted out: close as `opted_out` with no message and no TMS write. Otherwise pick the opener for the reason code (or the plain reschedule opener when the brand forced a re-attempt) in `preferred_language`, or English when it is null [SD-15], limited to the brand's languages (SD-25). Never guess from the pincode [SD-14]. | State `OPENED`, the opener queued and posted through the gate into the customer's chat inbox, `reminder` job | Lease busy: the job runs again 1 s later. |
| 6 | Delivery | The customer's chat screen fetches the thread | The opener becomes `delivered` | First contact is set (SD-23) | — |
| 7 | Rolling sweep (worker, continuous) | Sweep position | Read one page at a time in class P2, so each open NDR is re-checked about every 15 minutes. At the end of a cycle, up to 20 NDRs not seen in it are looked up by AWB; those the TMS has closed end their conversations. | Upserts and closures | A failing sweep waits on its own and never delays the cursor tick |

First contact makes **no TMS request**, because the NDR event already has what the opener needs [Arch A3]. On the web chat, first contact also depends on the customer opening the chat (SD-16, SD-44).

### 3.2 F2: customer turn in the web chat (asynchronous)

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Chat API | `POST /api/chat/threads/{id}/messages` with a `client_message_id` | Check the chat session owns the thread. Dedupe on (`webchat`, `client_message_id`). An exact STOP sets the contact's suppression flag in this transaction (D6). | Inbound message row (raw text, access-controlled), `last_inbound_at`, a `process_inbound` job. 202 at once. | Not the customer's thread: 404. Double submit: the first message id. |
| 2 | Claim | Job | Take the conversation lease (T2) | Lease and fencing token | Lease held: put the job back with a 1 s delay |
| 3 | Rules in code | Raw text | Exact STOP, STOP phrases, abuse, callback request. Script detection. In the address flow, the address lexicons and the address parser (no LLM). In `CONFIRMING`, yes and no keyword covers for the 4 languages. | A result from the rules, or "needs the LLM" | — |
| 4 | Mode check | Conversation | `human` mode and not a STOP: mark the message processed and stop. | — | — |
| 5 | Mask and understand | Raw text, the known PII, the last 4 visible messages | Masker makes `MaskedText`. Gateway call with a schema (§4.8). One retry. | Understanding: language, intent, details. Cost record. Timeline `LLM_CALL` and `INTENT` (metadata only). | Invalid or timed out twice: clarifying reply, counted as a try [Arch §8] |
| 6 | Decide | State, observation, brand config | Interrupt precedence (§2.4), date resolution, pincode check, flow table | Next step: ask, confirm, write, close or hand over | Invalid detail: ask again, tries + 1, up to 3 (SD-22) |
| 7 | Commit | Decision | In one transaction: write request (ledger, outbox row), the fenced state change, the replies as `queued` messages, timeline, jobs, NOTIFY (D1) | Conversation, messages, outbox, timeline, SSE event | Token mismatch: roll back, alert `lease_lost`, the job runs again |
| 8 | Send | Queued messages | The gate checks opt-out, mode, the one-reminder rule, the channel's capabilities and the guardrail, in a transaction that locks the message, conversation and contact, then hands the message to the web chat provider. | Message `sent`; `chat_events` NOTIFY; the customer's browser fetches the thread | Blocked: `blocked` with the reason, timeline `MESSAGE_BLOCKED`. A provider error: `send_message` job (T19). |
| 9 | Write (after a yes) | Write handle | Write-back execute (§3.4) within 20 s | Write status; `decide_after_write` commits the result and its reply | Still pending: reply "we're confirming your booking". The worker keeps retrying. |
| 10 | STOP plan | State `STOPPING` | Advance the STOP plan (§3.6) | — | — |

### 3.3 F3: eval turn (synchronous, graded)

It runs the same stages as F2, with these differences:
- It runs inline in the web process, with a hard deadline of 35 s [Arch §4.5]; the lease wait is 10 s less.
- It uses the eval channel provider, so replies are collected into the HTTP response.
- TMS calls use the **grader's key**, through that key's in-memory bucket. The key is read back from its sealed copy if the web process restarted (DEV-032).
- A write left pending at the deadline gets no background retry. It goes to the ops queue [Arch §4.5].
- The STOP plan runs inline before the response returns, because graders check TMS state.

```mermaid
sequenceDiagram
  autonumber
  participant G as Grader
  participant H as Eval hook (web)
  participant T as TurnService
  participant W as Write-back
  participant L as Grader-key bucket
  participant X as TMS
  G->>H: POST /api/eval/conversations/{id}/messages "Haan sahi hai"
  H->>T: handle_inbound(conversation, message, deadline now + 35 s)
  T->>T: take lease, load CONFIRMING (reattempt 2026-12-26 morning)
  T->>T: yes matched by keyword rule, no LLM call
  T->>W: request reattempt - ledger check, outbox row, key K
  W->>L: admit P0
  W->>X: POST /reattempt with Idempotency-Key K
  X--xW: 502, write applied but response lost
  W->>W: backoff with jitter
  W->>L: admit P0
  W->>X: POST /reattempt with Idempotency-Key K
  X-->>W: 200 with idempotent-replay true
  W->>T: confirmed (replayed)
  T->>T: closing reply, gate, record, release lease
  H-->>G: 200 with messages
```

### 3.4 F4: write-back

**Ledger rules.** These are checked in the same transaction that moves the conversation to `WRITING`, after locking the shipment row:

| # | Rule | Source |
|---|---|---|
| L1 | At most one **active or successful** write (`pending`, `sent`, `confirmed`, `reconciled`) per (NDR, action type). A database partial unique index backs it. `rejected` and `failed` rows do not count. | [Arch], T6 |
| L2 | A confirmed or reconciled `reattempt` is final. No second re-attempt, from the agent or the desk. | [SD-13, SD-24] |
| L3 | Once the shipment is `RTO_CONFIRMED`, or an RTO write has succeeded, every write is refused except `opt_out`. L3 is checked again just before each write is sent, so a queued write can't undo an RTO. | [SD-19, SD-20] |
| L4 | STOP writes `opt_out` only. Writes the customer had already confirmed settle first, an `rto` last, because the TMS refuses writes after an opt-out. | [SD-41, SD-46, SD-20] |
| L5 | A request that repeats an active write with the same payload returns that write and adds nothing. | Idempotent request |

**Execution:**

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Request | Conversation, action, payload | Canonical payload. Key derivation (§4.10). Ledger check. Insert the outbox row as `pending`. | Outbox row. Timeline `WRITE_REQUESTED`. | Ledger refuses: timeline `WRITE_REFUSED`; the caller gets `refused(reason)` |
| 2 | Check before send | Outbox row | L3 again. A retry more than 30 min after the first attempt reads the shipment first (T8). | — | Read fails: no blind retry; the next round is scheduled |
| 3 | Attempt | Outbox row | Set `sent`, attempt + 1. Limiter admit at P0. POST with `Idempotency-Key`. Up to 4 attempts inline. | Response | — |
| 4 | Classify | Response | 2xx: `confirmed` (timeline `WRITE_REPLAYED` if replayed). 409 or 422: `rejected(code)`. Other 4xx: `rejected` with an alert. 429: wait `Retry-After` if the deadline allows. 5xx or timeout: back off with base 0.5 s, factor 2, full jitter, cap 8 s. | New status | — |
| 5 | Reconcile | Outcome still unknown | Read the shipment (the caller's priority inside a turn, P3 in the background) and match the evidence in the table below | `reconciled`, or still `pending` | — |
| 6 | Later | `pending` (live only) | `write_retry` job at first attempt +1, +5, +15 and +60 min. When the write settles, a `write_settled` job lets the conversation apply it. Maintenance gives any unsettled write without a job a new one. | Final status | Schedule used up: `failed`, alert `writes_failed`, then the ops queue |

**Reconciliation evidence**, from fields and timeline events seen in the sandbox [Obs]:

| Action | The change counts as applied when |
|---|---|
| `reattempt` | `status = REATTEMPT_SCHEDULED` and `next_attempt` matches {date, slot} |
| `address` | Timeline has an `ADDRESS_UPDATED` event after our first attempt (2 min slack), and `address.pincode` matches. Write responses mask line1. |
| `payment-mode` | `payment_mode = PREPAID_PENDING`, or a `PAYMENT_LINK_SENT` event after our first attempt |
| `rto` | `status = RTO_CONFIRMED` |
| `opt-out` | `opted_out = true` |

### 3.5 F5: timers

Each timer is a row in the `job` table. Every handler first checks a **guard on fire** and does nothing if the guard fails, so replies never need to cancel jobs (T4).

| Timer | Armed when | Due | Guard on fire | Action |
|---|---|---|---|---|
| `first_contact` | NDR stored | Now, in priority order | State `NEW`, agent mode | F1 stage 5 |
| `reminder` | Opener committed | +12 h live, +5 min for eval conversations [SD-12], T17 | State `OPENED`, agent mode, the customer has never written, no reminder yet, not opted out, the opener was sent | Post the single reminder. State `REMINDED`. Arm `handover`. |
| `handover` | Reminder sent | +12 h live, +5 min eval [SD-12] | State `REMINDED`, agent mode, the customer has never written | `HANDED_OVER(no_reply)`. Ops queue. No TMS write [Req], no customer message. |
| `write_retry` | Live write left `pending` | Retry schedule (§3.4) | Write still unsettled, and not scheduled for later | F4 stage 6 |
| `stop_plan` | STOP on a live conversation | Now, then every 30 s while the plan is in flight | State `STOPPING` | §3.6 |

### 3.6 F6: STOP

1. A code rule matches STOP before any LLM call [Arch]. An exact STOP also sets the suppression flag in the transaction that stores the message (D6).
2. **One transaction** sets the contact's suppression flag, moves the conversation to `STOPPING`, records the STOP plan (opt-out, after the writes still in flight), and queues the one STOP confirmation [SD-09, SD-41, SD-46]. A booking or fix already made stays.
3. The STOP confirmation is the last message the gate lets through: one per contact. From the moment the transaction commits, every other send to that contact is blocked, whatever the TMS returns [Arch §7].
4. The plan runs through F4: first the writes still in flight (RTO last), then `opt_out`. It runs inline after the STOP turn, and then from the `stop_plan` job every 30 s until it is done. In an eval turn it runs inline before the response returns; one that cannot finish goes to the desk (`stop_unsettled`).
5. When the opt-out is written the conversation closes as `opted_out`. A failed opt-out or a lost earlier write sets `needs_ops`.
6. A STOP on a second shipment of an already opted-out contact writes that shipment's opt-out too, with no second confirmation (SD-43).

### 3.7 F7: human takeover and desk actions

| # | Stage | Input | Processing | Output |
|---|---|---|---|---|
| 1 | Takeover | `POST …/takeover` with `If-Match: <version>` | Atomic update: mode `human`, assigned to this user. It does not wait for the lease. The gate blocks agent sends from then on (I3). | 200, or 409 `TAKEN_BY_OTHER` or `VERSION_CONFLICT` |
| 2 | Desk reply | Text | Assigned user only. Guardrail (SD-24). Then the gate (opt-out, mode). | 201, message `author = human`, at once in the customer's chat |
| 3 | Desk write | Action and payload | Assigned user or an ops lead. Under the lease, with the same domain checks (date window, pincode, brand's allowed actions), the same ledger and the same key as the agent. A desk opt-out runs the STOP plan with no confirmation message. | 202 `{write_id, status}`. Timeline `source = human`. |
| 4 | Hand back | `POST …/handback` | Assigned user or an ops lead (SD-24). Mode `agent`. The agent picks up on the next customer message. | 200 |
| 5 | Resolve | `POST …/ops-resolved` with a note | `needs_ops` cleared. A handed-over conversation closes, keeping `handed_over`. The note is masked before it goes on the timeline. | 200 |

### 3.8 F8: live updates and metrics

The worker and the web process commit, then `NOTIFY rescue_events` (console) or `chat_events` (customer chat) with ids and status only, never PII. The web process listens and fans each event out to SSE clients: every ops client for `rescue_events`, only the owning customer's tabs for `chat_events`. The client then fetches the details over the authenticated API. On reconnect, a gap that can't be filled makes the server send `resync`, and the client reloads (T11). Metrics are computed from our own tables on request [Arch §5.2], with a 5-second cache.

### 3.9 PII boundary

| Data | Database | Logs | Timeline | LLM prompt | Console | Customer chat | TMS |
|---|---|---|---|---|---|---|---|
| Phone | Encrypted, plus a keyed hash for lookup | Redacted | ✘ | Placeholder `[phone number]` | ✔ [Arch A5] | Sign-in only | Already held by the TMS |
| Name | Encrypted | ✘ | ✘ | `[customer name]` | ✔ | ✘ | Already held |
| Address line1, landmark, city, pincode | Encrypted | Pincodes redacted | ✘ | **Never sent**, not even masked, while collecting an address [Arch §5.3]. Elsewhere `[address]`, `[landmark]`, `[city]`, `[pincode]`. | ✔ | In the confirm-back of their own address | Sent in the address write |
| Customer message text | Raw, access-controlled | ✘ | ✘ | Masked only | ✔ raw | Their own | ✘ |
| Grader TMS key | Encrypted, until 7 days after the last eval call | ✘ | ✘ | ✘ | ✘ | ✘ | Bearer header |
| Our TMS key, LLM key, PII encryption key | ✘ (env only) | ✘ | ✘ | ✘ | ✘ | ✘ | — |

Raw PII is kept for the pilot plus 30 days, then masked or replaced by `purge-raw-pii`. Masked timelines, outcomes, cost records, phone hashes and opt-outs are kept (SD-26, SD-48). No third-party messaging service receives customer data: the web chat is our own.

---

## 4. API Contracts

### 4.0 Conventions

- JSON in UTF-8. Timestamps are ISO-8601. Re-attempt dates are `YYYY-MM-DD` **in IST** [Arch A2].
- Ids are opaque strings. Conversation, message and write ids are ULIDs.
- Errors use the envelope the TMS uses: `{"error": {"code": "UPPER_SNAKE", "message": "human text", "fields"?: {...}}}` (T12). An invalid request body is 400 `BAD_REQUEST`.
- Console endpoints need a session cookie. State-changing requests also need a matching `Origin` header. Chat endpoints need a chat session cookie.
- Cursor (keyset) pagination: `?cursor=&limit=` returns `{"items": [...], "next_cursor": null | "..."}` (T13).

### 4.1 Eval hooks (fixed by the hackathon; only when `EVAL_HOOKS_ENABLED=true`)

The paths and bodies are kept exactly as given [Req §10.2]. With the flag off, the routes are not mounted and both paths return the plain **404**.

**`POST /api/eval/conversations`**

```jsonc
// request
{ "awb": "DLVA43B100000", "tms_api_key": "<grader key>" }
// 201 response
{ "conversation_id": "01JH…", "messages": [ { "text": "Namaste! …" } ] }
```

| Behaviour | Contract |
|---|---|
| Lookup | `GET /v1/ndr?awb=` with the caller's key (class P1). Use the item's own `status` field: the `status` filter does not apply when `awb` is given [Obs, n=1]. |
| Key handling | The key goes into the in-memory eval key store with its own bucket, shared by every conversation with the same key. It is also stored sealed until 7 days after the last eval call, and never logged (DEV-032). `tenant_ref` = the first 8 hex characters of SHA-256(key), used as a label only. |
| Repeat call for the same open NDR | Returns the **existing** active eval conversation and its opener. No new opener, no new conversation (T16). |
| Errors | 400 `BAD_REQUEST` (missing field). 401 `TMS_KEY_REJECTED` (the TMS refused the key). 404 `NDR_NOT_FOUND` (no NDR, or no usable phone). 409 `NDR_CLOSED` (the NDR is closed in the TMS). 409 `CONVERSATION_BUSY` (a web chat conversation already holds this NDR). 502 `TMS_UNAVAILABLE` (lookup failed after retries). |

**`POST /api/eval/conversations/{id}/messages`**

```jsonc
// request
{ "text": "Main ghar pe nahi tha, parso subah theek hai" }
// 200 response, sent only after the agent has finished acting, write-back included
{ "messages": [ { "text": "…" } ] }
```

| Behaviour | Contract |
|---|---|
| Timing | Returns after F3 completes, or at the 35 s deadline with the honest "confirming" reply [Arch §4.5]. The hosting proxy timeout must be at least 40 s (H3). |
| Messages | Zero or more agent texts in send order. Zero when the conversation is in human mode or is closed. Messages the agent sent on its own (the reminder) wait as `awaiting_pickup` and come **first** in the next response (H1). |
| Busy | Another turn holds the lease past the wait: 409 `CONVERSATION_BUSY`. |
| Errors | 404 `CONVERSATION_NOT_FOUND`. 409 `EVAL_SESSION_EXPIRED` (no key in memory and no unexpired stored key). 400 for an empty text. A closed conversation still takes a message without a key; it runs the normal turn, which needs no TMS. |

### 4.2 Customer web chat (SD-16)

| Method and path | Purpose | Request | Response and errors |
|---|---|---|---|
| `POST /api/chat/login` | Sign in by phone number, no password | `{phone}` | 204 and a chat cookie (`HttpOnly; Secure; SameSite=Strict`, 7 days). 422 `BAD_PHONE`. |
| `POST /api/chat/logout` | Sign out | — | 204 |
| `GET /api/chat/threads` | The customer's chats, newest first | — | `[{id, brand, item, open, last_text, last_at, unread}]` |
| `GET /api/chat/threads/{id}/messages` | The thread; marks our messages delivered | `after` | `{items: [{id, mine, text, at}], next_cursor}`, 100 a page. 404 `THREAD_NOT_FOUND`. |
| `POST /api/chat/threads/{id}/messages` | Send | `{client_message_id: uuid, text}` | 202 `{message_id}`. 400 `BAD_REQUEST`. 404. |
| `POST /api/chat/threads/{id}/read` | Read receipt | `{up_to_message_id}` | 204 |
| `GET /api/chat/stream` | SSE: `{conversation_id, message_id}` for this customer's chats | `Last-Event-ID` | §4.5 |

A session covers our own TMS tenant only. A thread that is not the customer's is always 404, never 403. The customer sees their own messages and our messages that are `sent`, `delivered` or `read`; `queued`, `blocked` and `failed` messages are never shown.

### 4.3 TMS webhook receiver

`POST /api/tms/webhook`. The body is `ndr.created`. How the TMS authenticates the call is open (ARCHITECTURE.md Q10), so any caller is accepted. The receiver reads at most 64 kB, logs only the event type and the `ndr_id` when they look like codes, sends `NOTIFY poll_hint`, and returns **202**. It never creates an NDR itself: polling is the source of truth [Arch].

### 4.4 Console API

| Method and path | Purpose | Request | Response and errors |
|---|---|---|---|
| `POST /api/auth/login` | Log in | `{username, password}` | 204 and a session cookie (`HttpOnly; Secure; SameSite=Strict`, 12 h). 401 `BAD_CREDENTIALS`. No lockout (SD-56). |
| `POST /api/auth/logout` | Log out | — | 204 |
| `GET /api/auth/me` | Current user | — | `{id, username, role: "desk" \| "ops_lead"}` |
| `GET /api/conversations` | Live list | Filters `state, outcome, reason_code, brand, language, mode, needs_ops, is_new, assigned_to, channel, q` (exact AWB or NDR id), plus `cursor, limit` | `{items: [ConversationSummary], next_cursor}` |
| `GET /api/conversations/{id}` | Conversation view | — | `ConversationDetail` |
| `GET /api/shipments/{awb}/timeline` | Shipment timeline | `cursor, limit` | `{items: [TimelineEvent], next_cursor}` |
| `POST /api/conversations/{id}/takeover` | Take over | `If-Match: <version>` | 200 `{mode, assigned_to, version}`. 409 `TAKEN_BY_OTHER` or `VERSION_CONFLICT`. 428 `IF_MATCH_REQUIRED`. |
| `POST /api/conversations/{id}/handback` | Hand back to the agent | — | 200. 403 `NOT_ASSIGNED` if not assigned to you (an ops lead can force it, SD-24). |
| `POST /api/conversations/{id}/messages` | Desk reply | `{text}` | 201 `Message`. 403 `NOT_ASSIGNED`. 409 `OPTED_OUT`, `MESSAGE_BLOCKED`. 422 `GUARDRAIL_BLOCKED` with the term (SD-24). |
| `POST /api/conversations/{id}/actions` | Desk write | `{action: "reattempt" \| "address" \| "prepaid" \| "rto" \| "opt_out", payload}` | 202 `{write_id, status}`. 403 `NOT_ASSIGNED`. 422 `VALIDATION_FAILED`. 409 `LEDGER_REFUSED` (reason `ALREADY_BOOKED`, `AFTER_RTO`, `DUPLICATE`, or `REATTEMPT_PENDING` for an RTO while a re-attempt is pending, SD-53), `CONVERSATION_BUSY`. |
| `POST /api/conversations/{id}/ops-resolved` | Clear an ops-queue item | `{note}` | 200 |
| `GET /api/metrics` | Metrics | `from, to` (required), `brand`, `channel` | `Metrics`. 400 `BAD_RANGE`. |
| `GET /api/alerts` | Health alerts | — | `[{kind, since, detail}]` |
| `GET /api/brands` | Brand config | — | `[BrandConfig + {updated_at, updated_by}]` |
| `PUT /api/brands/{brand}` | Change brand config (ops lead only, SD-24) | `{tone?, languages?, allowed_actions?, ops_contact?}` | 200. 403 `FORBIDDEN`. 422 `VALIDATION_FAILED`. |
| `GET /api/stream` | SSE | `Last-Event-ID` | §4.5 |

**Alert kinds:** `feed_order_violation`, `feed_id_pattern_changed`, `feed_count_mismatch`, `sweep_cycle_overrun`, `worker_stale`, `writes_failed`, `jobs_dead`, `lease_lost`, `tms_auth_failed`, `tms_schema_mismatch`, `tms_validation_mismatch`, `tms_write_client_error`, `llm_misconfigured`, `draft_unreadable`, `guardrail_template_block`.

**Main schemas**, shown in short form:

```jsonc
ConversationSummary {
  id, ndr_id, awb, brand, reason_code, channel: "webchat"|"eval",
  language: "en"|"hinglish"|"hi"|"ta"|null,
  state, mode: "agent"|"human", assigned_to: int|null,      // an ops user id
  outcome: string|null, needs_ops: bool, needs_ops_reason: string|null,
  is_new: bool, deadline_at, first_contact_at|null, last_message_at|null,
  cost_usd: {low, high}|null,       // US dollars (SD-49)
  version: int, updated_at
}
ConversationDetail = ConversationSummary + {
  customer: { name, phone, preferred_language, opted_out },   // raw, console only [Arch A5]
  ndr: { attempt_no, attempted_at, courier_remark, payment_mode, cod_amount, address, items },
  messages: [Message], writes: [WriteAction], pending_details: object, tries: object, stop_plan|null
}
Message { id, direction: "in"|"out", author: "customer"|"agent"|"human"|"system",
          text, language, kind: "opener"|"reply"|"reminder"|"stop_confirm"|"handover"|"human"|"inbound",
          delivery: "queued"|"sent"|"delivered"|"read"|"failed"|"blocked"|"awaiting_pickup"|"received",
          block_reason|null, at }
WriteAction { id, action, payload, status, reject_code|null, attempts, replayed,
              source: "agent"|"human", created_at, settled_at|null }
TimelineEvent { id, awb, type, source: "ingestion"|"agent"|"human"|"tms"|"system", at, details }  // details masked
```

**Metrics**, with definitions from requirements §2.1. The window is conversations opened in `[from, to)`:

```jsonc
Metrics {
  window: {from, to}, brand: string|null, channel: string|null,
  attempted,                 // conversations started (§2.1)
  contacted,                 // opener delivered (SD-23)
  replied, resolved,         // resolved: terminal outcome other than handed_over (SD-23)
  rescued,                   // rescued_* outcomes [SD-01]
  reattempt_success_rate,    // rescued ÷ attempted [SD-02, SD-03]
  by_outcome: {rescued_*, rto, opted_out, abuse_closed, closed_in_tms, handed_over: {<reason>: n}},
  time_to_first_contact: { new_ndrs: {p50, p90, within_30_min_pct}, backlog: {p50} },  // seconds [SD-06, SD-44]
  time_to_resolve: {p50, p90, from_failed_attempt_p50}, // seconds, from first contact (SD-23)
  cost: { currency: "USD",   // each figure {low, high}, null while any call is unpriced
          total, rescued_cost, non_rescued_cost,
          avg_cost_per_attempt, effective_cost_per_rescue,
          target_per_rescue: 0.111, target_met },
  open_ndrs,                 // open in the TMS and not handled by us, now, not the window [SD-55]
  by_channel: { webchat: {…same figures…}, eval: {…} }   // always present (SD-31)
}
```

### 4.5 Server-Sent Events (`GET /api/stream`, `GET /api/chat/stream`)

| Stream | Event data (ids and status only) | Client action |
|---|---|---|
| Console | `{type: "conversation.updated", conversation_id, state?, mode?}` | Update the row. Refetch the detail if it is open. |
| Console | `{type: "message.created", conversation_id, message_id}` | Refetch the conversation if it is open |
| Console | `{type: "write.updated", conversation_id, write_id, status}` | Update the write badge |
| Console | `{type: "alert.raised" \| "alert.cleared", kind}` | Banner |
| Chat | `{conversation_id, message_id}` (only the customer's own chats) | Refetch the thread and the list |
| Both | `event: resync` | Reload |

Each event carries an `id:` of the form `<boot id>-<n>`. A reconnect with a `Last-Event-ID` from the same boot replays the gap from a ring of the last 1,000 events; otherwise `resync`. A heartbeat comment goes out every 20 s so proxies keep the connection open.

### 4.6 Health

- `GET /healthz`: 200 while the process is up.
- `GET /readyz`: 200 when the database is reachable and the newest migration is applied, else 503. The body includes `worker_heartbeat_age_s`.

### 4.7 TMS API as consumed

All calls go through the TMS client (I1). Errors come back as `{"error": {"code", "message"}}` [Obs]; only `code` is read.

| Our method | TMS call | Class | Success [Obs] | Errors seen [Obs], then our handling |
|---|---|---|---|---|
| `list_ndr(status, page)` | `GET /v1/ndr?status=&page=&per_page=50` | P1 cursor poll, P2 sweep and baseline | `{data[], page, per_page, total, next_page}` | 5xx retry. 429 shared block. |
| `find_ndr(awb)` | `GET /v1/ndr?awb=` | P1 eval start, P2 closure lookups | One item with its own `status` | Empty: `NDR_NOT_FOUND` |
| `get_shipment(awb)` | `GET /v1/shipments/{awb}` | The turn's priority inside a turn, P3 in the background | `{awb, brand, status, payment_mode, cod_amount, address, next_attempt, opted_out, timeline[{at, event, detail}]}` | 5xx retry (6–14% of reads, all recovered within 3 retries) |
| `check_pincode(pin)` | `GET /v1/pincodes/{pin}` | P0 | `{pincode, valid, serviceable}` | Non-numeric input gives 404 "No such route", so the code format check runs first and only 6-digit values are sent. Answers are cached 24 h. |
| `reattempt(awb, {date, slot, note})` | `POST …/reattempt` | P0 | Shipment snapshot, `REATTEMPT_SCHEDULED`. The NDR leaves the open feed. | 422 `BAD_DATE`, `BAD_SLOT`: `rejected`, ask again, alert `tms_validation_mismatch`. 409 `OPTED_OUT`: `rejected`, close as opted out. |
| `update_address(awb, {line1, landmark, city, pincode})` | `POST …/address` | P0 | Snapshot with line1 masked. Status stays `NDR`. The NDR **stays open**. | 422 `BAD_PINCODE`, `NOT_SERVICEABLE`: `rejected`, ask again |
| `switch_prepaid(awb)` | `POST …/payment-mode {"mode":"prepaid"}` | P0 | `PREPAID_PENDING`, `payment_link` set. The NDR **stays open**. | — |
| `rto(awb, {reason})` | `POST …/rto` | P0 | `RTO_CONFIRMED` | 409 `OPTED_OUT` when the opt-out came first, so a confirmed RTO goes before an opt-out |
| `opt_out(awb)` | `POST …/opt-out {}` | P0 | `opted_out: true`. A booked slot is **not** cancelled. | — |
| `register_webhook(url)` | `POST /v1/webhooks` | P3, set-up only | — | — |
| `create_test_ndr(...)` | `POST /v1/sandbox/ndr` | P3, tests only | New AWB. Any `awb` we send is ignored [Obs]. | — |

General rules:
- Every write sends `Idempotency-Key` (§4.10) and makes exactly one attempt; write-back owns retries. A repeated key returns the stored response with `idempotent-replay: true` [Obs 20/20].
- Timeouts are 3 s to connect and 10 s to read, capped by the caller's deadline. Reads retry 5xx and network errors up to 3 times.
- Any other 4xx (400, 401, 403, 404) on a write is `rejected` and raises an alert. A 401 or 403 on our own key raises `tms_auth_failed`; on a grader's key it becomes `TMS_KEY_REJECTED`.
- An AWB is checked against `[A-Za-z0-9_-]{1,64}` before it is put in a path, because eval requests supply it.

### 4.8 LLM gateway

Contract: `understand(input: UnderstandInput) -> Understanding | GatewayError`. One task, one schema. The LLM never writes text that goes to the customer. Replies come from templates (T10).

```jsonc
UnderstandInput {
  message: MaskedText,                 // only the masker can create this type (I2)
  recent_turns: [[role, MaskedText]],  // last 4 at most
  flow: "reschedule"|"prepaid"|"refusal"|"cancel"|"generic",
  state: "OPENED"|"REMINDED"|"COLLECTING"|"CONFIRMING"|"CLOSED",
  expecting: ["day","slot"] | ["slot"] | ["acceptance"] | ["reason"] | ["yes_no"] | [],
  language_hint: "en"|"hinglish"|"hi"|"ta"|null
}
Understanding {                         // checked against the schema. Anything else is invalid.
  language: "en"|"hinglish"|"hi"|"ta",
  intent: "schedule"|"confirm_yes"|"confirm_no"|"accept_prepaid"|"decline_prepaid"
        | "give_reason"|"cancel_order"|"not_ordered"|"discount_or_refund"
        | "change_booking"|"callback_request"|"off_topic"|"abuse"|"stop"|"unclear",
  schedule: { day: {kind:"relative", offset_days:int}
                 | {kind:"weekday", weekday:"mon".."sun"}
                 | {kind:"calendar", day:int, month:int} | null,
              slot: "morning"|"afternoon"|"evening"|null,
              clock_time: "HH:MM"|null } | null,         // code maps a clock time to a slot (H4)
  refusal_reason: "not_ordered"|"not_home"|"address_wrong"|"no_cash"|"changed_mind"|"other"|null,
  confidence: number                    // 0..1. Below 0.5 is treated as "unclear".
}
```

- The model receives a flat wire form of this schema, spelled out in the system prompt, plus today's IST date and weekday in the user message, so it can complete "on the 26th".
- **The LLM returns the expression ("+2 days", "Friday"), and code resolves the date** [Req §9, Arch].
- No address task exists. Address text is parsed by code [Arch §5.3].
- The `stop`, `abuse` and `callback_request` intents are backups only. The code rules run first.
- Validation: every key present, enums, ranges, and the day fields consistent with the day kind.
- Each answered call writes a cost record `{provider, model, input, output, cache_hit}` with `cost_usd_low` and `cost_usd_high`, and a timeline `LLM_CALL` with the prompt version. A call with no answer (timeout, connection error) writes no cost record.

### 4.9 Internal module ports

The signatures below are a summary; the LLD has the exact ones.

```text
TurnService
  start(conversation_id, deadline) -> TurnResult
  handle_inbound(conversation_id, message_id, deadline, wait) -> TurnResult
  on_timer(conversation_id, kind: "reminder"|"handover") -> TurnResult
  on_write_settled(conversation_id, write_id) -> TurnResult
  on_ndr_closed(conversation_id) -> TurnResult
  advance_stop_plan(conversation_id, deadline) -> TurnResult
  desk_action(conversation_id, user, action, payload, deadline) -> WriteStatusView
  ops_resolved(conversation_id, user, note: MaskedText)
TurnResult { state_after, outcome|null, outbound: [Message], writes: [WriteStatusView] }

Understanding
  detect_script(text) -> "latin"|"devanagari"|"tamil"|"mixed"|"none"
  rules.check(text, state, flow, language) -> Stop | Abuse | CallbackRequest | Yes | No | Cancel
                                            | Discount | AddressOk | AddressText | NeedsLLM
  mask(text, known: KnownPII) -> (MaskedText, PlaceholderMap)   // the map never leaves the process

DomainRules
  resolve_day(expr, slot, now) -> Resolved{date, slot} | Rejected(reason: "past"|"beyond_window"|"sunday"|"slot_passed"|"ambiguous", options)
      // today_ist ≤ date ≤ today_ist + 3, not a Sunday. Weekday = the next one on or after today.
      // A rejection gives the valid dates for the reply.
  parse_address(raw_text, previous_draft) -> AddressParse{draft, added, pincode_candidate, pincode_format, missing}
      // landmark markers: "near", "opp", "behind", "ke paas", "ke saamne", Tamil "அருகில்" …
  check_pincode(raw) -> BadFormat | Serviceable | NotServiceable | CheckUnavailable
      // digits normalised (Devanagari and Tamil numerals, spaces), then ^[1-9][0-9]{5}$, then TMS (cached 24 h)
  brand(brand_name) -> BrandConfig{tone, languages[], allowed_actions[], ops_contact}

ReplyComposer
  compose(ReplySpec{template refs, kind}, language, tone) -> ComposedMessage
  guardrail.check(text, language, reviewed_template) -> Pass | Block(reason, term)
      // reviewed templates skip the promise lexicon ("we can't offer a discount" would trip it)
      // but still get the placeholder and length checks; the script is checked when templates load

OutboundGate
  send(message_id) -> Sent | Blocked(reason: "opted_out"|"human_mode"|"reminder_already_sent"
                                     |"window_closed"|"cannot_initiate"|"guardrail") | Deferred | Failed

ChannelProvider  (webchat | eval)
  capabilities {can_initiate, session_window, supports_templates, delivery_receipts, max_text_chars, pickup_delivery}
  send(conversation, Text{body} | Template{key, language, params}) -> {external_id|null, delivery} | ChannelError(kind, retryable)

WriteBack
  request(conversation, action, payload, source) -> WriteHandle | Refused(reason)
  execute(write_id, deadline, priority, background) -> Confirmed | Reconciled | Rejected(code) | Pending | Failed

TmsClient(key_ref)        // our key: limiter shared through PostgreSQL. Grader key: memory bucket.
  (methods in §4.7, each takes a priority class and a deadline)

Recorder
  timeline(awb, type, source, masked_details)
  cost(conversation_id, units, cost_usd_low, cost_usd_high)
  raise_alert(kind, detail) / clear_alert(kind)
  notify(event)           // delivered only if the transaction commits
```

### 4.10 Idempotency key

```text
key          = "ndr1:" + conversation_id + ":" + action + ":" + payload_hash
payload_hash = first 16 hex characters of SHA-256(canonical_json(payload))
canonical    = keys sorted, no whitespace, strings NFC-normalised and trimmed, no time-dependent fields
```

- The `note` on a re-attempt and the `reason` of an RTO are fixed texts, with no timestamp, so a retry builds the same hash. An address pincode is reduced to its digits.
- The key is about 60 characters. The TMS's maximum key length is open (H6).
- Agent and desk writes derive the key the same way. An identical payload therefore collapses into one TMS effect, and the ledger refuses a different payload (L1).
- Why the payload is in the key: the TMS replays the first response for a reused key even when the payload differs [Arch §4.3].

### 4.11 Rate-limiter contract

`admit(key_ref, class, deadline) -> Admitted | DeadlineExceeded` (it waits internally until a slot is free).

- The window is a fixed clock minute, as seen in the sandbox [Obs]. For our own key, one row per (key label, minute) in PostgreSQL holds the request count; another row holds a shared `blocked_until`. The database clock decides the minute, so processes agree.
- A request is admitted if the key is not blocked and the total used in the minute is below that class's **ceiling**. The claim is one atomic `UPDATE … WHERE used < ceiling RETURNING`.
- 5xx responses count against the window [Arch]. A 429 moves `blocked_until` to now + `Retry-After` (1–120 s) for every process; it only ever moves later. A key that is only blocked resumes at `blocked_until`, not at the next minute.
- A grader's key uses the same algorithm in memory, one bucket per distinct key [Arch §4.5].

| Class | Used for | Ceiling (total used in the minute; `RATE_CEILING_P0..P3`) | Expected use at pilot scale |
|---|---|---|---|
| **P0** | Writes, and reads that block a customer reply (pincode check, in-turn reconciliation) | 27 | Under 1 a minute on average, in bursts |
| **P1** | First-contact work: cursor poll, eval-start lookup | 20 | About 2 a minute |
| **P2** | Rolling sweep, forced full sweep, baseline, closure lookups | 12 | About 3 a minute |
| **P3** | Background reconciliation reads, set-up calls | 8 | About 0 |

Ceilings stop below 30 to leave a margin for clock skew between us and the TMS's window. P0 always keeps at least 7 slots a minute, and in practice about 22.

### 4.12 Timeline event types

`NDR_INGESTED`, `NDR_CLOSED_IN_TMS`, `CONVERSATION_OPENED`, `CONVERSATION_RESUMED`, `CONVERSATION_CLOSED`, `MESSAGE_IN`, `MESSAGE_OUT`, `MESSAGE_DELIVERY`, `MESSAGE_BLOCKED`, `LLM_CALL`, `INTENT`, `VALIDATION_FAILED`, `CONFIRM_REQUESTED`, `CONFIRMED`, `WRITE_REQUESTED`, `WRITE_REFUSED`, `WRITE_ATTEMPT`, `WRITE_CONFIRMED`, `WRITE_REPLAYED`, `WRITE_REJECTED`, `WRITE_RECONCILED`, `WRITE_FAILED`, `REMINDER_SENT`, `HANDED_OVER`, `TAKEOVER`, `HANDBACK`, `OPTED_OUT`, `ABUSE_FLAGGED`, `GUARDRAIL_TRIPPED`, `OPS_RESOLVED`. Each event has `source` and masked `details` (I6).

### 4.13 Configuration (environment variables)

Every variable is in `.env.example`, with a comment and a placeholder [CLAUDE.md §1].

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV` | `development` or `production`; API docs only in development | `development` |
| `WEB_HOST`, `WEB_PORT` | Where the web process listens; `0.0.0.0` in a container | `127.0.0.1`, `8000` |
| `FRONTEND_DIST` | Folder of the built frontend | `frontend/dist` |
| `DATABASE_URL` | PostgreSQL | — |
| `PII_ENCRYPTION_KEY` | Encryption at rest and the keyed phone hash (base64, 32 bytes) | — |
| `TMS_BASE_URL`, `TMS_API_KEY` | Our TMS tenant. Without the key the worker runs jobs but no ingestion. | — |
| `RATE_CEILING_P0` … `RATE_CEILING_P3` | §4.11 | 27, 20, 12, 8 |
| `LLM_API_KEY`, `LLM_MODEL` | The model; it must be registered in `app/llm/registry.py` | —, `deepseek-flash` |
| `EVAL_HOOKS_ENABLED` | Eval hooks on or off [Req §10.2] | `false` |
| `EVAL_TURN_TIME_LIMIT` | Deadline for an eval turn [Arch §4.5] | `35s` |
| `EVAL_NO_REPLY_DELAY` | Both waits for eval conversations [SD-12], T17 | `5m` |
| `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY` | Live waits [SD-12] | `12h`, `12h` |
| `POLL_INTERVAL`, `SWEEP_TARGET_CYCLE` | Ingestion [Arch §6] | `60s`, `15m` |
| `POSTGRES_PASSWORD` | Docker Compose only | — |

Model prices are in each model's pricing module, not in the environment (SD-49). The ops contact shown to customers lives in brand config (SD-22).

---

## 5. Non-Functional Requirements

### 5.1 Targets

| Requirement | Target | Approach |
|---|---|---|
| First contact, new NDRs | ≤ 30 min from the failed attempt [Req, SD-06]. Design budget for the opener to be posted: ≤ 3 min when the cursor poll finds the NDR, ≤ 16 min when only the sweep finds it (§5.2). | 60 s poll. First contact needs no TMS call. Job priority by deadline. First contact = opener delivered, so on the web chat it also waits for the customer (SD-23, SD-44). |
| Eval turn | Returns only after its writes are settled [Req]. Hard limit 35 s [Arch]. p95 ≤ 8 s when there is no 429. | Inline execution. Keyword rules for yes/no and STOP skip the LLM. P0 budget. |
| Live reply time | p95 ≤ 10 s from the customer's message to the reply in their chat | Job runner woken by `NOTIFY`; SSE to the browser |
| TMS rate | ≤ 30 req/min/key including retries. No 429s of our own making in steady state. | Ceilings in §4.11, shared window, shared `Retry-After`. Tested at 500 calls with 15% faults. |
| No double booking | 0 [Req] | Ledger L1–L3, derived key, replay, reconciliation, read before late retries. A fault soak of 1,000 outcomes in the integration suite. |
| Write durability | No confirmed customer outcome lost to a crash | Outbox row in the same transaction as `CONFIRMING → WRITING`. Recovery of unsettled writes every 10 min [Arch §8]. |
| Opt-out | 0 messages after the STOP confirmation [Req] | Suppression in the transaction that stores the STOP. The gate checks it in the sending transaction (I3). |
| No false promises | 0 [Req] | Reviewed templates, guardrail lexicon in 4 languages on every other text, tests on the gold `no_promise` samples |
| PII | 0 raw PII in prompts or logs [Req, SD-05] | `MaskedText` type (I2), allow-list logging (I8). The PII canary test fails if a seeded value shows up in a prompt, log, timeline, event, alert or job. |
| Outcome accuracy | ≥ 90% on the gold samples overall, and 100% on `opt_out`, `no_promise` and `close_politely` | The G1 eval harness, which exits non-zero when a target is missed. A paraphrase set for the address parser [Arch §5.3]. |
| Cost | ≤ $0.111 effective cost per rescue [Req, SD-49] | At most 2 LLM calls per customer turn (one retry), about 1 per conversation in practice (§5.3). Templates. The eval harness checks the upper cost per rescue in a live run. |
| Language | Reply in the customer's language and script [Req, B3] | Script detection, templates per language in their own script (checked at start-up), SD-25, SD-30. |
| Availability | An alert within 2 min of the worker stopping. The uptime commitment is open (Q12). | Heartbeats every 15 s, the web process checks every 30 s, `/readyz` |
| Recoverability | A restart resumes every live conversation, timer and write, and every eval conversation (DEV-032). A request in flight during the restart has to be sent again. | All state in PostgreSQL. Backups are the database host's (Q12). |
| Observability | Every turn can be traced by `conversation_id`. | JSON logs with allow-listed ids, the timeline, `/api/alerts` |
| Security | Console login with 2 roles and argon2id passwords. Eval hooks absent when off. Origin check on console writes. Chat sign-in by phone number only, accepted for the hackathon (SD-16, SD-45). Secrets in env only. | §4.1, §4.2, §4.4 [Arch §7]. Data retention: SD-26. |
| Desk usability | Find any conversation by AWB in one search. Take over in one click. Live updates within about 2 s. | Indexed filters, SSE |
| Testability | Every flow, state and signal pair covered by table-driven tests. TMS failures reproduced on demand. | Flow tables as data. Fake TMS with fault injection. |

### 5.2 Budgets

**First contact for a new NDR** (pilot, cursor poll working):

| Step | Worst case |
|---|---|
| NDR shows up in the TMS feed after `attempted_at` | Open (H7) |
| Cursor poll finds it | ≤ 60 s, plus one window if P1 is starved (≤ 60 s) |
| Job claimed | ≤ 1 s (NOTIFY), 1 s fallback |
| Opener built (template, no LLM, no TMS) | < 1 s |
| Posted to the chat inbox (or returned by the eval hook) | < 1 s |
| **Total, excluding the TMS lag** | **≤ about 3 min.** If the cursor misses it: ≤ about 16 min through the rolling sweep. Delivery then waits for the customer to open the chat. |

**Eval turn (35 s)**: lease and load < 0.1 s. LLM 1–3 s, plus one retry within an 8 s call limit. Pincode check < 1 s (8 s limit). Write < 1 s, plus retries with backoff (cap 8 s, 20 s limit per write). One `Retry-After` wait of up to 33 s fits on its own [Obs]. Two of them do not, which is when the honest "confirming" reply applies.

### 5.3 10x scenario for critical paths

The pilot baseline is derived from the sandbox: 2,000 NDRs over 5 days, about **400 new NDRs a day per key** [Derived]. In the gold samples, 93% of customers reply, and there are about 1.7 customer turns per conversation (499 turns / 300) [Derived].

| Path | Pilot | 10x | Breaks? | Response |
|---|---|---|---|---|
| New NDR discovery (cursor poll) | about 2 req/min | about 2–3 req/min (≈ 2.8 new NDRs a minute fits in a page) | No | — |
| **Rolling sweep of the open feed** | about 2,000 open = 40 pages, about a 15 min cycle at 3 req/min | about 20,000 open = 400 pages. **About 130 min a cycle** at 3 req/min, and a 15 min cycle would need about 27 req/min. | **Yes. First to break.** The safety net for a missed NDR falls behind the 30-minute target. | Alert `sweep_cycle_overrun` when a cycle takes more than twice its target. A longer cycle is safe only if ids always rise (Q15). Otherwise more keys (Q11) or a `since`/sort filter (Q4). |
| **Start-up full sweep** | 40 requests, about 1.5–2 min | 400 requests, about 15–20 min of the whole budget | **Yes** | Full sweep on first boot only, or when forced. Restarts carry on from the stored cursor (T15). |
| Open-feed growth from handled NDRs | Address and prepaid fixes leave the NDR open [Obs, SD-10, SD-11]. About 29% of conversations [Derived] means **about 115 a day** if the TMS never closes them. | About 1,150 a day | Grows over time even at pilot scale | Ask TMS Engineering (H5). The sweep cycle alert covers it. |
| Interactive TMS calls (P0) | About 1.3 per handled NDR, so about 0.4 a minute on average | About 4 a minute on average, about 12 at a peak three times the average | No | Ceilings keep at least 7 a minute, about 22 in practice |
| LLM calls | About 400 a day (keyword rules catch yes/no and STOP, and address turns skip the LLM) | About 4,000 a day | No. Cost grows linearly. | DeepSeek allows 2,500 concurrent requests per account; the limit is declared in the model's module |
| Database rows | About 28 per conversation, so about 11k a day | About 110k a day, about 40M a year | No | Indexes on filters. Done jobs older than 7 days and rate windows older than a day are deleted. |
| Concurrent turns | A few | Tens (graders in parallel) | **Would**, if a lock held a database connection for a 35 s turn | Lease row with short transactions (T2) |
| Eval hooks across web processes | One web process | Scaling the web tier out | **Yes, for the eval hooks** (the rate-limit count lives in one process's memory) | One web process, or sticky routing by `conversation_id` (T18) |
| Console and SSE | 40 desk users | Same users, about 1 event a second | No | Events carry ids only. Keyset lists. |
| Customer chat SSE | One stream per open chat tab | Ten times as many | No | One `LISTEN` connection fans out; a slow client is dropped with `resync` |
| Ops queue | About 7% no-reply [Derived 21/300] plus other handovers, about 30–40 a day | About 300–400 a day for a 40-person desk | No | `needs_ops` filter in the console |

**Conclusion.** Writes, LLM, database and console scale linearly with plenty of room. Discovery does not, because it is tied to the 30 req/min key limit and to the size of the open feed. That is the scaling question to take to TMS Engineering (Q4, Q11, Q15, H5).

---

## 6. Trade-offs & Alternatives

These are the decisions this HLD adds. The architecture-level decisions are in ARCHITECTURE.md §12 and are not repeated here. Entries marked † get the five-question analysis in §6.1.

| # | Decision | Chosen | Alternative | Rationale |
|---|---|---|---|---|
| T1 | How a turn runs | One `TurnService`. Eval turns and desk actions run inline in the web process. Web chat turns run as a job in the worker. | Web chat turn inline in the chat request. Everything through the job queue, with eval waiting on a job. | Graded and live behaviour share one code path. The chat API answers at once. The eval hooks must be synchronous anyway. |
| T2 † | Serialising each conversation | A lease row (`lease_owner`, `lease_until` = 60 s) with a fencing-token check on commit. Short transactions. | Session advisory lock. `SELECT FOR UPDATE` in a long transaction. An in-process mutex. | An advisory lock or a long transaction holds a pooled connection for the whole turn, up to 35 s. Parallel grader turns would use up the pool. A mutex doesn't work across processes. Cost: a crashed turn blocks its conversation for up to 60 s. |
| T3 | Gate checks | Check opt-out, mode and the one-only rules and send in one transaction that locks the message, conversation and contact | Trust the state read at the start of the turn; a short read, then send | Closes the race where a takeover or STOP lands mid-turn, and two senders cannot both pass "only one". Cost: a network provider would hold a connection for up to 5 s. |
| T4 | Timers | Guard on fire, no cancellation | Cancel or delete the job when the customer replies | A cancellation that never happens can't cause a bug. Cost: a few jobs run and do nothing. |
| T5 † | Running a write | Inline first within the turn's deadline. The outbox is the durable record. The worker retries live writes. Eval writes get no background retry. | Always asynchronous through the worker | Graders check TMS state right after the turn. A live customer hears "booked" straight away. |
| T6 † | Write statuses | Add `rejected`. The ledger counts only active or successful writes. | Treat a 4xx as `failed` | After a 422 the customer must be able to give a corrected value. That is a new payload and a new key, and the ledger has to allow it. |
| T7 | Key derivation | Conversation, action and a SHA-256 of the canonical payload. Fixed note text. | A random UUID stored on the outbox row | If two outbox rows are ever created for one outcome, the TMS collapses them. Required by Arch §4.3. The canonical form and fixed note keep the hash stable between retries. |
| T8 | Late retries | Read shipment state before any attempt more than 30 min after the first | Retry blindly with the same key | How long the TMS keeps a key is open (H6). If it has forgotten the key, a blind retry could book twice. |
| T9 | PII boundary | `MaskedText` type, allow-list logging, PII canary test | A masking convention plus a regex log filter | A leak shows up as a type error or a failed test, not in a review. |
| T10 | Replies and guardrail | Templates only. The guardrail skips the lexicon for reviewed templates and runs on all other text, desk messages included (SD-24). | LLM phrasing for some turns. Guardrail on every text. | Cost, safety, correct native script. A template that refuses a discount would trip the lexicon. Trade-off: replies sound stiffer. |
| T11 | Live updates | `LISTEN/NOTIFY` with ids only, then SSE, with `resync` | The web process polls the database. Redis pub/sub. WebSockets. | Gets worker changes to the web process with no new service. No PII on the notification channel. The 8 kB payload limit is plenty for ids. |
| T12 | Error format | Same envelope as the TMS | RFC 9457 problem+json | One error shape across our API and the TMS. The console only needs `code`. |
| T13 | Console pagination | Keyset cursor | Offset | Stable while new rows keep arriving |
| T14 | New versus backlog | `is_new` = first seen after the baseline sweep, which is recorded once in poll state | NDR older than 30 min when found = backlog | The age rule would label a late-found new NDR as backlog and hide exactly the misses the metric is for [SD-06]. |
| T15 † | Start-up sweep | Full sweep on first boot or when forced. Otherwise carry on from the stored cursor plus the rolling sweep. | Full sweep on every start-up [Arch §6] | At 10x a full sweep costs 400 requests, 15 min or more of budget, on every deploy. |
| T16 | Eval start called twice | Return the existing active conversation | Always start a new one | Avoids a double opener and conflicting write paths if a grader retries. |
| T17 | No-reply delays | Chosen per conversation: eval-started ones use `EVAL_NO_REPLY_DELAY` | One switch for the whole environment | The public instance may serve graders and pilot customers at the same time [SD-12]. |
| T18 † | Eval key and process count | One web process, or sticky routing by `conversation_id`. Key stored encrypted for 7 days (DEV-032) | Request counts in PostgreSQL, so any process can serve the turn | Restarts are expected during grading. The rate limit is still counted in one process. |
| T19 | Message delivery | At least once: record as queued, send, mark sent; a sweep resends what a crash left queued | At most once | After a crash, a rare repeated message does less harm than a reply that never arrives. |
| T20 | City in an address write | Carried from the NDR and shown in the confirm-back, so the customer can correct it | Ask for the city every time | The pincode endpoint returns no city. One question fewer. Mismatch risk: H11. |

### 6.1 Five-question analysis

The framework asks five questions of each non-trivial decision:
1. What forces the decision?
2. What are the real options?
3. What evidence is there, and of what kind?
4. What fails at 10x or under faults?
5. How reversible is it, and what would change our mind?

**T2: lease row for serialising conversations**
1. Each conversation must handle one turn at a time, across two processes [Arch §8]. Eval turns can last 35 s [Arch §4.5].
2. Advisory lock, row lock in a long transaction, lease row, in-process mutex.
3. [Arch] two processes share the database. Small managed PostgreSQL plans allow a few dozen to about a hundred connections. How many grader turns run in parallel is not known in advance.
4. With an advisory lock, 50 parallel turns pin 50 connections and the pool runs out. With a lease, a crash blocks one conversation for 60 s.
5. Easy to reverse: the lock sits behind one `acquire/release` port. The lease's edge cases (expiry while a slow write is in flight) are limited by the 35 s deadline being shorter than the 60 s lease, and by idempotent writes.

**T5 and T6: inline-first writes, plus the `rejected` status**
1. "Return only after the agent finishes acting, incl. TMS write-back" [Req §10.2]. No double booking [Req]. Lost responses happen [Req].
2. Inline only, asynchronous only, or inline first with an outbox. For 4xx: `failed` or `rejected`.
3. [Obs] 422 codes for bad date, slot and pincode. Replays 20 of 20. 0 lost responses in 40 sandbox writes, so the lost-response path is proven with our fake TMS [Arch §4.5].
4. Under faults: retries use the same key, and the ledger stops duplicates. At 10x, writes stay well within P0.
5. Hard to change later, because the status model is in the schema and the metrics. That is why it is fixed now.

**T15: full sweep on first boot only**
1. The start-up sweep costs budget on every deploy and gets worse as the open feed grows (H5).
2. Every start-up, first boot only, or never (cursor plus rolling sweep from day one).
3. [Arch §6] 40 requests and about 80–110 s at pilot scale. [Derived] about 400 at 10x.
4. The risk is NDRs added during downtime. The cursor poll finds them if ids rise; if not, the count check forces a sweep and the rolling sweep finds them within one cycle.
5. A small code change. We'd go back to every start-up if the order check ever fires in production (Q15).

**T18: eval hooks need one web process**
1. The grader's request count is in one process's memory, and restarts are expected during grading (DEV-032).
2. One process, sticky routing, or also move the request count to PostgreSQL. The key is already stored encrypted with a time limit.
3. [Arch] the deployment is one web and one worker process.
4. Breaks only when the web tier scales out, which the pilot doesn't need.
5. Easy to reverse. Sticky routing is a load-balancer setting.

---

## 7. Open Questions

Only questions for a stakeholder or about an external system remain. The design states the behaviour that is built for each; the answers could tune it.

| # | Question | Owner | Affects | Built behaviour |
|---|---|---|---|---|
| H3 | Does the chosen host's proxy allow requests of 40 s or longer? (part of Q12) | Project owner | Eval timing | The eval turn is capped at 35 s |
| H4 | How do clock times ("5 baje") map to the morning, afternoon and evening slots, and which of today's slots can still be booked? | TMS Engineering | `resolve_day` | Before 12:00 morning, 12:00–16:00 afternoon, after 16:00 evening; today's morning until 12:00 and afternoon until 16:00. The confirm-back catches mistakes, and a `BAD_SLOT` raises an alert. |
| H5 | Do NDRs that stay open after an address update or prepaid switch ever close in the TMS, and when? | TMS Engineering | Sweep cost (§5.3) | The sweep cycle alert |
| H6 | How long does the TMS keep an `Idempotency-Key`, and how long may a key be? (extends Arch A4) | TMS Engineering | T8 threshold, §4.10 | Read first after 30 min; keys of about 60 characters |
| H7 | How long after `attempted_at` does an NDR appear in the feed? | TMS Engineering | First-contact budget | Measured from `attempted_at` in the metrics |
| H8 | Does the TMS enforce the no-Sunday rule? | TMS Engineering | Alert noise only | Enforced in code either way |
| H10 | How well are names typed in Devanagari or Tamil caught when the NDR has the name only in Latin script? | Testing | Masker recall | Caught after a self-introduction marker; the PII canary measures it |
| H11 | Will the TMS accept an address whose city doesn't match the new pincode? | TMS Engineering | T20 | The NDR's city unless the customer names one |
| Q2, Q8, Q9, Q10, Q11, Q12, Q15 | Open in ARCHITECTURE.md §14: LLM data retention; opt-out scope; voice; TMS webhook authentication; production limits; hosting; id order | See ARCHITECTURE.md | — | See ARCHITECTURE.md |

Answered and built: H1 (a reminder waits as `awaiting_pickup` and comes first in the next eval response), H2 (a repeated eval start returns the existing conversation). The WhatsApp questions H9 and H12 no longer apply.

---

## 8. Refinements to ARCHITECTURE.md (applied 2026-12-24)

The project owner accepted these on 2026-12-24, and they are applied in ARCHITECTURE.md.

| # | Section | Change |
|---|---|---|
| R1 | §5.1 data model | Add a **Job** entity (durable timers and work), and **Process heartbeat**. Add write status `rejected` with a reject code. On Conversation, add the channel, `version`, lease fields, `needs_ops` with a reason, a tries counter. On Message, add `kind` and `delivery`. On Poll state, add `baseline_completed_at`. NDR key becomes (`tenant_ref`, `ndr_id`). |
| R2 | §6, §4.1 | Full sweep on first boot or when forced, not on every start-up (T15) |
| R3 | §3 outbound gate | The gate reads mode and opt-out fresh on every send (T3) |
| R4 | §4.5, §10 | Eval hooks need one web process or sticky routing (T18) |
| R5 | §8 | Conversations are serialised by a lease row with a fencing token (T2) |
| R6 | §3 TMS client | Priority classes P0–P3 mapped and ceilings set as in §4.11 |
| R7 | §4.3 | Read before any retry more than 30 min after the first attempt (T8) |
| R8 | §12 | Add T2, T5–T6, T15, T17 and T18 to the trade-offs table |

---

## Appendix A. How bias was checked

The skill asks for a "zero cognitive bias" check on every design decision. In this HLD that meant five things:
1. **Separate evidence from assumption.** Every claim carries a label ([Obs], [Derived], [Req] …). Single observations are marked as such (for example the `awb` filter, n=1, and 0 lost responses in 40 writes). What an external system has not confirmed is in §7.
2. **Steelman the alternative.** Each choice in §6 names its strongest alternative and its own cost.
3. **No anchoring on the earlier design.** Decisions were taken as given, but they were tested at 10x. The weak spots found are recorded as refinements (R2, R4), not hidden.
4. **Watch for metrics that flatter.** Definitions were checked for ways they could make results look better than they are: the new-versus-backlog rule (T14), the effective cost including failed attempts (§2.1), "resolved" not counting handovers (SD-23), and which NDRs count in `within_30_min_pct` (SD-44).
5. **Don't decide what stakeholders own.** Every customer-facing or policy question went to `STAKEHOLDERS_SIMULATION.md` and was decided there by the project owner.
