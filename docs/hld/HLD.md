# HLD: Dellivery NDR Rescue Agent

**Status:** Accepted by the project owner on 2026-12-24. Revised the same day when the project owner changed the customer channel from a Telegram bot to the WhatsApp Cloud API (SD-16). The WhatsApp parts (§2.4, §3.1, §3.2, §4.2, §4.13) were written after that decision and have not been reviewed yet.
**Superseded in part (2026-12-24):** the project owner later dropped WhatsApp. The customer channel is now a WhatsApp-style web chat in the same frontend as the ops console (SD-16), and the LLM is DeepSeek or Gemini. The WhatsApp parts of this HLD (§2.2 I9, §2.4 undeliverable openers, §3.1 stages 5–6, §3.2 stage 1 and 8, §4.2, §4.4 demo recipient, §4.13 `WHATSAPP_*` variables) no longer apply. The low-level design replaces them ([`docs/lld/09-customer-channels.md`](../lld/09-customer-channels.md), [`docs/lld/10-http-api.md`](../lld/10-http-api.md); list of changes in [`docs/lld/README.md`](../lld/README.md) §9). The rest of this HLD stands.
**Inputs:** [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md) (M1–M6, G1–G2, B1–B3, §10), [`ARCHITECTURE.md`](../../ARCHITECTURE.md) (approved 2026-12-24), [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md), and the sandbox experiment logs (kept locally, not committed).

**How this relates to ARCHITECTURE.md.** The architecture sets the structure and the key decisions. It leaves out API contracts and schemas on purpose. This HLD adds:
- where each module runs;
- the conversation and write state machines;
- data flow with the input and output of every stage;
- the interface contracts;
- non-functional targets with budgets;
- a 10x analysis of the critical paths.

It does not reopen approved decisions. Where the analysis found a weak spot in one, it proposed a refinement (§8). The project owner accepted the refinements, and they are applied in ARCHITECTURE.md.

**Stack.** The stack in ARCHITECTURE.md §11 is not signed off, so the contracts here do not depend on a language. The only platform features assumed are PostgreSQL's (advisory locks, `FOR UPDATE SKIP LOCKED`, `LISTEN/NOTIFY`). PostgreSQL itself is part of the approved design (ARCHITECTURE.md §1).

**Evidence labels.** These mark where each claim comes from, so assumptions stay visible:
- **[Req]** the requirements
- **[SD-xx]** a stakeholder decision
- **[Arch]** the approved architecture
- **[Obs]** seen in the sandbox, with the sample size when it was small
- **[Derived]** computed from the data files
- **[Asm]** an assumption
- **[Prop]** a value or choice introduced by this HLD rather than taken from an input (accepted with the HLD)

Stakeholder questions SD-21 to SD-26 were raised while writing this HLD, and the project owner has decided them. SD-27 to SD-29 came from the switch to WhatsApp: SD-27 (opt-in at checkout) and SD-28 (demo allow-list) are decided, and SD-29 (template wording and undeliverable openers) is *Proposed*. All are in `STAKEHOLDERS_SIMULATION.md`.

---

## 1. Overview

The NDR Rescue service picks up failed cash-on-delivery attempts (NDRs) from the Dellivery TMS. It reaches the customer on a chat channel in their language and script, and works out one fix: a new slot, a corrected address, a switch to prepaid, or a cancellation the customer has confirmed. It writes that outcome back to the TMS exactly once and records every step on a per-shipment timeline. The NDR desk gets a live console with filters, conversation views, human takeover and the cost and rescue metrics from requirements §2.1. The goal is to bring pilot RTO from 31% to under 24%, at an effective cost of ₹10 or less per rescue [Req].

The design has three properties that everything else follows from:
1. **Code decides and the LLM interprets.** A table-driven state machine owns every decision about writes. The LLM only maps a masked customer message to a schema-checked intent [Arch].
2. **Every TMS effect is durable and idempotent.** Writes go through an outbox ledger with a key derived from the action and its payload, retries, and reconciliation by reading shipment state. The TMS is flaky, rate-limited to 30 req/min/key, and sometimes loses the response to a write that succeeded [Req, Arch].
3. **One code path for graded and live traffic.** The eval hooks run the same `TurnService` that serves WhatsApp customers, only synchronously. A passing grade therefore says something about the live system.

The service is one deployable: a web process and a worker process over one PostgreSQL database [Arch]. The binding constraint is the TMS rate limit, not compute. At 10x volume the rolling feed sweep is the first thing to break (§5.3).

---

## 2. Component Architecture

### 2.1 Component and process diagram

```mermaid
flowchart LR
  subgraph PEOPLE["People and test clients"]
    CUST["Customer<br/>(WhatsApp)"]
    DESK["Desk and Ops Head<br/>(browser)"]
    GRD["Graders and<br/>eval harness"]
  end

  subgraph EXT["External services"]
    WAAPI["WhatsApp Cloud API<br/>(Meta Graph API)"]
    TMS["Dellivery TMS"]
    LLM["Hosted LLM"]
  end

  subgraph WEB["Web process"]
    HTTP["HTTP edge<br/>console API + auth, SSE hub,<br/>WhatsApp webhook, TMS webhook,<br/>eval hooks (env flag)"]
    EVK["Eval key store<br/>(memory only)"]
  end

  subgraph WRK["Worker process"]
    POLL["Poller + rolling sweep<br/>(one at a time, advisory lock)"]
    JOBS["Job runner<br/>first contact, inbound turns,<br/>timers, write retries"]
  end

  subgraph CORE["Domain core (same code, loaded by both processes)"]
    TURN["TurnService<br/>orchestrator + flow tables"]
    UND["Understanding<br/>script detection, STOP and abuse rules,<br/>PII masker"]
    GW["LLM gateway<br/>accepts MaskedText only"]
    RULES["Domain rules<br/>dates and slots, address parser,<br/>pincode check, brand config"]
    COMP["Reply composer<br/>templates + guardrail"]
    GATE["Outbound gate<br/>opt-out, takeover, one reminder"]
    CHAN["Channel adapters<br/>whatsapp, eval"]
    WB["Write-back<br/>ledger, outbox, reconcile"]
    TC["TMS client<br/>limiter, retry, pagination"]
    REC["Recorder<br/>timeline, cost, NOTIFY"]
  end

  DB[("PostgreSQL")]

  CUST <--> WAAPI
  WAAPI -->|webhook| HTTP
  DESK <-->|HTTPS + SSE| HTTP
  GRD -->|"/api/eval/*"| HTTP
  TMS -.->|ndr.created hint| HTTP
  HTTP -->|eval turn, inline| TURN
  HTTP -->|enqueue inbound job| DB
  EVK -.->|grader key| TC
  JOBS --> TURN
  JOBS <--> DB
  POLL --> TC
  POLL --> DB
  TURN --> UND
  UND --> GW
  GW --> LLM
  TURN --> RULES
  RULES --> TC
  TURN --> WB
  WB --> TC
  TC --> TMS
  TURN --> COMP --> GATE --> CHAN
  CHAN --> WAAPI
  CHAN -->|eval replies| HTTP
  TURN --> REC
  WB --> REC
  REC --> DB
  DB -->|"LISTEN/NOTIFY (ids only)"| HTTP
```

The components and their responsibilities are those in ARCHITECTURE.md §3. This HLD adds three things. `TurnService` is the single entry point of the orchestrator. The *Recorder* is the one writer of the timeline, the cost records and the change notifications. The *eval* channel adapter collects replies for the synchronous eval response.

### 2.2 Invariants

Each invariant below names one component as the only path to something. This keeps the safety rules in a few places that can be tested.

| # | Invariant | Enforced by |
|---|---|---|
| I1 | Only the **TMS client** sends requests to the TMS, and every request passes the rate limiter. | Module boundary. The HTTP library is imported only there. |
| I2 | Only the **LLM gateway** calls the LLM, and it accepts only a `MaskedText` value, which only the PII masker can create. | Type boundary plus a CI test that seeds fake PII and scans prompts (§5). |
| I3 | Only the **outbound gate** calls a channel adapter. At send time it reads the current opt-out and takeover state from the database, not a copy taken when the turn started. | Module boundary. The fresh read closes the STOP and takeover races (T3). |
| I4 | Only **TurnService** changes a conversation's state, and only while it holds that conversation's lease. Every commit checks the lease's fencing token. | Lease with fencing token (T2). |
| I5 | Only **Write-back** creates outbox rows or calls TMS write methods. Each request passes the ledger rules (§3.4). | Module boundary plus a database unique constraint (§3.4). |
| I6 | The **timeline** is append-only and holds masked details only. | Insert-only repository. Masked fields by type. |
| I7 | LLM output is **data, never a command**. Dates, pincodes, writes and promises are decided by code from validated fields. | Schema validation in the gateway (§4.8). |
| I8 | **Logs are deny-by-default.** Only allow-listed fields are written. Message text is logged masked or not at all. | Structured logger with a field allow-list. A redaction filter backs it up [Arch §5.3]. |
| I9 | **Only allowed recipients, only allowed message types.** Outside production the gate sends only to allow-listed demo numbers, never to NDR phone numbers (SD-28). Free text goes out only inside the 24-hour WhatsApp window; otherwise only approved templates. | Outbound gate, checked on every send |

### 2.3 Process placement

| Module | Web process | Worker process | Notes |
|---|---|---|---|
| HTTP edge, auth, SSE hub | ✔ | | |
| Eval key store | ✔ | | Memory only [Arch §4.5]. Eval hooks therefore need **one web process** or sticky routing (T18). |
| TurnService and domain core | ✔ eval turns, desk actions | ✔ WhatsApp turns, timers | Same code. Placement depends only on who calls it. |
| Poller and rolling sweep | | ✔ | A PostgreSQL advisory lock keeps it to one poller [Arch]. |
| Job runner | | ✔ | `FOR UPDATE SKIP LOCKED`. Woken by `NOTIFY`, with a 1-second fallback poll [Prop]. |
| Write-back | ✔ inline in turns | ✔ inline in turns, plus background retries | Inline first, outbox as the durable record (T5). |
| Heartbeat | ✔ | ✔ | Each process updates `process_heartbeat` every 15 s. A stale worker raises a console alert (§5). |

### 2.4 Conversation state machine (shared skeleton)

Each reason-code flow (§2.5) fills in the same skeleton. Interrupts can happen in any open state.

```mermaid
stateDiagram-v2
  [*] --> NEW: NDR stored
  [*] --> OPENED: eval start, opener returned
  NEW --> OPENED: opener template sent
  NEW --> HANDED_OVER: opener undeliverable, SD-29
  OPENED --> HANDED_OVER: opener reported failed, SD-29
  OPENED --> COLLECTING: reply, details missing
  OPENED --> CONFIRMING: reply, all details valid
  OPENED --> REMINDED: no reply after reminder delay
  REMINDED --> COLLECTING: reply
  REMINDED --> CONFIRMING: reply, all details valid
  REMINDED --> HANDED_OVER: no reply after handover delay
  COLLECTING --> COLLECTING: missing or invalid, ask again
  COLLECTING --> CONFIRMING: all details valid
  COLLECTING --> HANDED_OVER: tries used up, SD-22
  CONFIRMING --> WRITING: customer says yes
  CONFIRMING --> COLLECTING: customer corrects
  WRITING --> CLOSED: write confirmed or reconciled
  WRITING --> COLLECTING: TMS rejected, ask again
  WRITING --> HANDED_OVER: write unresolved or failed
  HANDED_OVER --> COLLECTING: late reply, SD-22
  CLOSED --> [*]
```

**Interrupts, in precedence order.** The first match wins:

| # | Interrupt | Detected by | Result |
|---|---|---|---|
| 1 | **STOP** | Code. Exact match on the trimmed word, case ignored [Arch]. | Suppression on at once. Write plan from §3.6. One confirmation, then outcome `opted_out`. |
| 2 | **Abuse** | Code: keyword list per language. The LLM is the backup [Arch]. | Polite close with the ops contact (SD-22), no write. Outcome `abuse_closed`. Flagged in the console. |
| 3 | **Cancel or "not ordered"** | LLM intent | Confirm the cancellation, then write RTO [SD-04]. |
| 4 | **Discount or refund ask** | LLM intent, or the guardrail lexicon on input | Decline. Offer a re-attempt or a return. No promise. |
| 5 | **Change after booking** | LLM intent, in a state after a confirmed re-attempt | The booking stands. Hand to ops [SD-13]. |
| 6 | **Off-topic** | LLM intent | Steer back to the delivery, then stay in the current state. |
| 7 | **NDR closed in the TMS** | Ingestion or the sweep | Outcome `closed_in_tms`. No write [Arch §4.4]. |

`NEW` is the state before the opener goes out. Outside production a conversation stays in `NEW` until a desk user assigns it an allow-listed demo number (SD-28).

**Mode.** The `agent` / `human` mode is separate from state. In `human` mode, inbound messages are stored and shown to the desk. No agent reply is composed, and every agent send is blocked at the gate (I3).

**Terminal outcomes**, which feed the metrics in §4.4:
- `rescued_reattempt`, `rescued_address`, `rescued_prepaid` [SD-01, SD-02]
- `rto`, `opted_out`, `abuse_closed`, `closed_in_tms`
- `handed_over` (with a reason: `no_reply`, `undeliverable`, `tries_exhausted`, `write_unresolved`, `change_request`, `no_allowed_action`)

### 2.5 Flow table

| Flow | Used for | Details collected | Checked in code | Confirm-back shows | TMS write | Outcome |
|---|---|---|---|---|---|---|
| **Reschedule** | `CUSTOMER_NOT_REACHABLE`, `FUTURE_DELIVERY_REQUESTED` | day expression, slot | Date resolves to today … +3 days IST, not Sunday, slot one of 3 (§4.9) | Weekday and date, slot | `reattempt` | `rescued_reattempt` |
| **Address** | `ADDRESS_ISSUE` | line1, landmark, pincode. City is carried from the NDR unless the customer names one (T20). | Pincode format, then serviceability (B2) | Full address | `address` (no re-attempt write after it [SD-11]) | `rescued_address` |
| **Prepaid** | `COD_NOT_READY` | acceptance | Brand allows prepaid (G2) | "Switch to online payment. The link comes from Dellivery." | `payment-mode` (no re-attempt write after it [SD-10]) | `rescued_prepaid` |
| **Refused at door** | `CUSTOMER_REFUSED` with remark "Refused at door" | reason, then the fix that fits | As the chosen fix | As the chosen fix | That fix's write, or `rto` | As the chosen fix, or `rto` [SD-04] |
| **Cancel** | "Not ordered", or any flow heading to RTO | explicit cancellation | — | "Cancel and return the order?" | `rto` | `rto` [SD-04] |
| **Fallback** | Main fix declined | — | Allowed actions | — | — | Next option. Cancel is always the last option (SD-22). |

Which refusal flow applies comes from the NDR's `courier_remark`. In the data it is "Customer says not ordered" (130) or "Refused at door" (136) [Derived]. The customer's first reply can move a conversation from one to the other.

### 2.6 Write action lifecycle

```mermaid
stateDiagram-v2
  [*] --> pending: confirmed outcome, ledger allows
  pending --> sent: attempt n, same key
  sent --> confirmed: 2xx, or a replay of the stored response
  sent --> rejected: 409 or 422, a definite no
  sent --> sent: 5xx, timeout or 429, retry with the same key
  sent --> reconciled: retries used up, shipment read shows the change
  sent --> pending: retries used up, change not seen, retry later
  pending --> failed: retry limit reached, ops queue
  confirmed --> [*]
  reconciled --> [*]
  rejected --> [*]
  failed --> [*]
```

`rejected` is new compared with ARCHITECTURE.md §5.1 (refinement R1). A 422 such as `BAD_DATE` or `NOT_SERVICEABLE` is a definite "not applied". The conversation must then be free to ask again and send a corrected write, which has a different payload and so a different key (T6).

---

## 3. Data Flow

Each table lists stage by stage what goes in, what is done, what comes out or is stored, and what happens on failure.

### 3.1 F1: NDR ingestion to first contact

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Poll tick (worker, every 60 s, sooner after a webhook hint) | Poll state: cursor, baseline time | Take the poller advisory lock. Read the pages after the cursor plus one page back, in class **P1** (§4.11). | NDR pages | 5xx: back off and retry. 429: shared `Retry-After` block. Lock held elsewhere: skip this tick. |
| 2 | Feed checks | Page `total`, ids | Count check, order check, id-pattern check [Arch §6] | Possibly a forced full sweep (class P2) and a console alert | — |
| 3 | Store | NDR items | Upsert by (`tenant_ref`, `ndr_id`) and ignore duplicates. Encrypt name, phone and address. Deadline = `attempted_at` + 30 min. `is_new` = first seen after the baseline sweep finished (T14) [SD-06]. | `ndr_event` row, timeline `NDR_INGESTED` (masked) | The transaction rolls back and the next tick reads the page again. Dedupe makes that safe. |
| 4 | Plan contact | New rows | Create a conversation in `NEW` and a `first_contact` job. New NDRs go first, then by deadline [Arch §4.1]. | Conversation and job | — |
| 5 | First-contact job | Conversation, NDR, brand config | Pick the recipient: the NDR phone in production, the assigned demo number otherwise (SD-28). With no demo number yet, the job does nothing and the console shows "assign demo number". Send the opener WhatsApp template for the reason code in `preferred_language`, or English when it is null [SD-15]. Never guess from the pincode [SD-14]. | Outbound message (`sent`), state `OPENED`, `reminder` job | Retryable send error: job retries with backoff. Undeliverable: `HANDED_OVER(undeliverable)` (SD-29). |
| 6 | Delivery status | WhatsApp status webhook for the opener | Match by WhatsApp message id | `delivered`: first contact is set (SD-23). `failed`: `HANDED_OVER(undeliverable)` (SD-29). | Unknown message id: ignored and logged |
| 7 | Rolling sweep (worker, continuous) | Sweep position | Read a few pages per cycle in class P2, so each open NDR is re-checked about every 15 minutes. NDRs the TMS has closed end their conversations. | Upserts and closures | As stage 1 |

First contact makes **no TMS request**, because the NDR event already has what the opener needs [Arch A3].

### 3.2 F2: customer turn on WhatsApp (asynchronous)

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Webhook | Signed WhatsApp webhook POST | Check `X-Hub-Signature-256` against the app secret, on the raw body. For each message: dedupe on the WhatsApp message id; find the conversation by sender (hash of `from`, or the assigned demo number outside production). If one sender has several active conversations, use the message being replied to (`context.id`), else the most recent one, and flag it (T21). Set the 24-hour window to now + 24 h. Status entries update message delivery. | Inbound message row (raw text, access-controlled) and a `process_inbound` job. Reply 200 at once. | Bad signature: 401. Unknown sender: one generic reply, no conversation. |
| 2 | Claim | Job | Take the conversation lease (T2) | Lease and fencing token | Lease held: put the job back with a 1 s delay |
| 3 | Mode and closed checks | Conversation | `human` mode: store, notify the desk, stop. Closed: only STOP has an effect [SD-20]. | — | — |
| 4 | Rules in code | Raw text | STOP and abuse rules. Script detection. In an address state, the address parser (no LLM). In `CONFIRMING`, yes and no keyword lists for the 4 languages. | A result from the rules, or "needs the LLM" | — |
| 5 | Mask and understand | Raw text and the known PII | Masker makes `MaskedText`. Gateway call with a schema (§4.8). One retry. | Understanding: language, intent, details. Cost record. Timeline `LLM_CALL` (metadata only). | Invalid or timed out twice: clarifying template [Arch §8] |
| 6 | Decide | State, understanding, brand config | Interrupt precedence (§2.4), date resolution, pincode check | Next step: ask, confirm, write, close or hand over | Invalid detail: ask again, tries + 1, up to the limit (SD-22) |
| 7 | Write (after a yes) | Confirmed outcome | Write-back request and execute (§3.4), turn deadline 20 s [Prop] | Write status | Still pending: reply "we're confirming your booking". The worker keeps retrying. |
| 8 | Reply | Template id, parameters, language, brand tone | Compose. Fill placeholders back in. Guardrail on any text that is not a template. Gate check with a fresh read. Send: free text inside the 24-hour window, otherwise the matching WhatsApp template. | Message rows, Telegram message | Gate blocks: timeline `MESSAGE_BLOCKED`. Send error: retry job (T19). |
| 9 | Commit | New state | Commit the state if the fencing token still matches. Arm or disarm timers by state. Release the lease. `NOTIFY`. | Conversation, timeline, SSE event | Token mismatch: abort and raise an alert |

### 3.3 F3: eval turn (synchronous, graded)

It runs the same stages as F2, with these differences:
- It runs inline in the web process, with a hard deadline of 35 s [Arch §4.5].
- It uses the eval channel adapter, so replies are collected into the HTTP response.
- TMS calls use the **grader's key**, through that key's in-memory bucket.
- A write left pending at the deadline gets no background retry. It goes to the ops queue [Arch §4.5].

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
  H->>T: handle(conversation, message, deadline now + 35 s)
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
  T->>T: closing reply, guardrail, gate, record, release lease
  H-->>G: 200 with messages
```

### 3.4 F4: write-back

**Ledger rules.** These are checked in the same transaction that moves the conversation to `WRITING`:

| # | Rule | Source |
|---|---|---|
| L1 | At most one **active or successful** write (`pending`, `sent`, `confirmed`, `reconciled`) per (NDR, action type). A database partial unique index enforces it. `rejected` and `failed` rows do not count. | [Arch], T6 |
| L2 | A confirmed or reconciled `reattempt` is final. No second re-attempt, from the agent or the desk. | [SD-13, SD-24] |
| L3 | Once the shipment is `RTO_CONFIRMED`, every write is refused except `opt_out`. | [SD-19, SD-20] |
| L4 | When STOP follows a booking, the plan is `rto` then `opt_out`, one after the other. `opt_out` waits until `rto` is in a final state. | [SD-08] |
| L5 | A request that repeats an active write with the same payload returns that write and adds nothing. | Idempotent request |

**Execution:**

| # | Stage | Input | Processing | Output and storage | On failure |
|---|---|---|---|---|---|
| 1 | Request | Conversation, action, payload | Ledger check. Canonical payload. Key derivation (§4.10). Insert the outbox row as `pending`. | Outbox row. Timeline `WRITE_REQUESTED`. | Ledger refuses: the caller gets `refused(reason)` |
| 2 | Attempt | Outbox row | Set `sent`, attempt + 1. Limiter admit at P0. POST with `Idempotency-Key`. | Response | — |
| 3 | Classify | Response | 2xx: `confirmed` (timeline `WRITE_REPLAYED` if replayed). 409 or 422: `rejected(code)`. 429: wait `Retry-After` if the deadline allows. 5xx or timeout: back off with base 0.5 s, factor 2, full jitter, cap 8 s [Prop]. | New status | — |
| 4 | Reconcile | Retries used up | Read the shipment (P0 inside a turn, P3 in the background) and match the evidence in the table below | `reconciled`, or still `pending` | — |
| 5 | Later | `pending` (live only) | `write_retry` job at +1, +5, +15 and +60 min [Prop]. **Read before any retry that comes more than 30 min after the first attempt** (T8). | Final status | Limit reached: `failed`, then the ops queue |

**Reconciliation evidence**, from fields and timeline events seen in the sandbox [Obs]:

| Action | The change counts as applied when |
|---|---|
| `reattempt` | `status = REATTEMPT_SCHEDULED` and `next_attempt` matches {date, slot} |
| `address` | Timeline has an `ADDRESS_UPDATED` event after our first attempt, and `address.pincode` matches. Write responses mask line1. |
| `payment-mode` | `payment_mode = PREPAID_PENDING`, or a `PAYMENT_LINK_SENT` event after our first attempt |
| `rto` | `status = RTO_CONFIRMED` |
| `opt-out` | `opted_out = true` |

### 3.5 F5: timers

Each timer is a row in the `job` table. Every handler first checks a **guard on fire** and does nothing if the guard fails, so replies never need to cancel jobs (T4).

| Timer | Armed when | Due | Guard on fire | Action |
|---|---|---|---|---|
| `first_contact` | NDR stored | Now, in priority order | Conversation not started | F1 stage 5 |
| `reminder` | Opener delivered | +12 h live, +5 min for eval conversations [SD-12], T17 | Open, agent mode, no inbound message since the opener, no reminder yet, not opted out | Send the single reminder, as a WhatsApp template (the customer has not opened the window). Arm `handover`. |
| `handover` | Reminder sent | +12 h live, +5 min eval [SD-12] | No inbound message since the reminder | `HANDED_OVER(no_reply)`. Ops queue. No TMS write [Req]. |
| `write_retry` | Live write left `pending` | Backoff schedule (§3.4) | Write still `pending` | F4 stage 5 |

### 3.6 F6: STOP

1. The code rule matches STOP before any LLM call [Arch].
2. **One transaction** sets the contact's suppression flag, moves the conversation to `STOPPING`, and records the write plan:
   - Nothing written yet: `[opt_out]` [SD-09].
   - Re-attempt booked: `[rto, opt_out]` [SD-08].
   - RTO already written: `[opt_out]` [SD-20].
   - Address updated or prepaid switch done: `[rto, opt_out]` [SD-21].
3. The one STOP confirmation is the last message the gate lets through. From the moment the transaction commits, every other send to that contact is blocked, whatever the TMS returns [Arch §7].
4. The write plan runs through F4. In an eval turn it runs inline before the response returns, because graders check TMS state.
5. If `rto` is rejected with 409 `OPTED_OUT`, someone opted the customer out earlier, so SD-08 can't be carried out. The case is flagged for ops.

### 3.7 F7: human takeover and desk actions

| # | Stage | Input | Processing | Output |
|---|---|---|---|---|
| 1 | Takeover | `POST …/takeover` with `If-Match: <version>` | Atomic update: mode `human`, assigned to this user. It does not wait for the lease. The gate blocks agent sends from then on (I3). | 200, or 409 `TAKEN_BY_OTHER` or `VERSION_CONFLICT` |
| 2 | Desk reply | Text | Assigned user only. Guardrail (SD-24). Gate (opt-out, recipients). Inside the 24-hour window: free text. Outside it: only the `ndr_desk_followup` template. | Message `author = human` |
| 3 | Desk write | Action and payload | The same domain checks (date window, pincode) and the same ledger and key as the agent | Write status. Timeline `source = human`. |
| 4 | Hand back | `POST …/handback` | Mode `agent`. The agent picks up on the next customer message. | 200 |

### 3.8 F8: live console updates and metrics

The worker and the web process both commit, then send `NOTIFY rescue_events` with ids and status only, never PII. The web process listens and fans each event out to SSE clients. The client then fetches the details over the authenticated API. On reconnect, a gap that can't be filled makes the server send `resync`, and the client reloads its list (T11). Metrics are computed from our own tables on request [Arch §5.2], with a cache of a few seconds.

### 3.9 PII boundary

| Data | Database | Logs | Timeline | LLM prompt | Console | TMS |
|---|---|---|---|---|---|---|
| Phone | Encrypted, plus a hash for lookup | ✘ | ✘ | Placeholder `[phone number]` | ✔ authenticated users [Arch A5] | Already held by the TMS |
| Name | Encrypted | ✘ | ✘ | `[customer name]` | ✔ | Already held |
| Address line1, landmark, city, pincode | Encrypted | ✘ | ✘ | **Never sent**, not even masked, while collecting an address [Arch §5.3]. Elsewhere `[address]`, `[pincode]`. | ✔ | Sent in the address write |
| Customer message text | Raw, access-controlled | Masked only | Masked only | Masked only | ✔ raw | ✘ |
| Grader TMS key | ✘ | ✘ | ✘ | ✘ | ✘ | Bearer header |
| Our TMS key, bot token, LLM key | ✘ (env only) | ✘ | ✘ | ✘ | ✘ | — |

Raw PII is kept for the pilot plus 30 days, then deleted or irreversibly masked. Masked timelines, outcomes and cost records are kept (SD-26).

**WhatsApp (Meta)** receives the recipient's phone number, the message text and the template parameters (brand and item name only, no customer name), because it delivers them. It is the messaging channel, not an AI service. The rule on third-party AI (SD-05) is unchanged.

---

## 4. API Contracts

### 4.0 Conventions

- JSON in UTF-8. Timestamps are ISO-8601 UTC. Re-attempt dates are `YYYY-MM-DD` **in IST** [Arch A2].
- Ids are opaque strings. `conversation_id` is a ULID [Prop].
- Errors use the envelope the TMS uses: `{"error": {"code": "UPPER_SNAKE", "message": "human text"}}` (T12).
- Console endpoints need a session cookie. State-changing requests also need a matching `Origin` header.
- Cursor (keyset) pagination: `?cursor=&limit=` returns `{"items": [...], "next_cursor": null | "..."}` (T13).

### 4.1 Eval hooks (fixed by the hackathon; only when `EVAL_HOOKS_ENABLED=true`)

The paths and bodies are kept exactly as given [Req §10.2]. With the flag off, both paths return **404**, so they look like they don't exist.

**`POST /api/eval/conversations`**

```jsonc
// request
{ "awb": "DLVA43B100000", "tms_api_key": "<grader key>" }
// 201 response
{ "conversation_id": "01JH…", "messages": [ { "text": "Namaste! …" } ] }
```

| Behaviour | Contract |
|---|---|
| Lookup | `GET /v1/ndr?awb=` with the caller's key (class P1). Use the item's own `status` field: in the sandbox the `status` filter didn't apply when `awb` was given [Obs, n=1]. |
| Key handling | The key goes into the in-memory eval key store with its own bucket, for the life of the conversation. It is never stored or logged [Arch §4.5]. `tenant_ref` = the first 8 hex characters of SHA-256(key), used as a label only. |
| Repeat call for the same open NDR | Returns the **existing** active conversation and its opener. No new opener, no new conversation (T16, open question H2). |
| Errors | 400 `BAD_REQUEST` (missing field). 401 `TMS_KEY_REJECTED` (the TMS returned 401). 404 `NDR_NOT_FOUND`. 409 `NDR_CLOSED` (the NDR is closed in the TMS). 502 `TMS_UNAVAILABLE` (lookup failed after retries). |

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
| Messages | Zero or more agent texts in send order. Zero when the conversation is in human mode or is closed. Proposed for Q13: messages the agent sent on its own (the reminder, the handover notice) wait in a queue and come **first** in the next response (H1). |
| Busy | Another turn holds the lease past the deadline: 409 `CONVERSATION_BUSY`. |
| Errors | 404 `CONVERSATION_NOT_FOUND`. 409 `EVAL_SESSION_EXPIRED` (the key was lost in a restart, so the turn cannot write). 400 for an empty text. |

### 4.2 WhatsApp Cloud API (webhook and send)

**Webhook:** `GET` and `POST /api/channels/whatsapp/webhook`, configured in the Meta app dashboard.

| Input | Handling |
|---|---|
| `GET` with `hub.mode=subscribe`, `hub.verify_token`, `hub.challenge` | If the token matches `WHATSAPP_VERIFY_TOKEN`, reply 200 with the `hub.challenge` value as plain text, otherwise 403. Meta makes this check when the webhook is set up. |
| `POST` header `X-Hub-Signature-256: sha256=<hex>` | HMAC-SHA256 of the **raw** body with `WHATSAPP_APP_SECRET`, compared in constant time. A mismatch gets 401. |
| `entry[].changes[].value.messages[]` | Fields used: `from`, `id`, `timestamp`, `type`, `text.body`, `context.id`. Dedupe on `id`. Routing as in F2 stage 1. Non-text types (image, audio, sticker) are stored, and the reply asks for text [Prop]. |
| `entry[].changes[].value.statuses[]` | Fields used: `id`, `status` (`sent`, `delivered`, `read`, `failed`), `errors[]`. Updates the message's delivery, and never moves it backwards (for example from `read` to `delivered`), because webhooks may arrive more than once or out of order [Asm]. An opener `delivered` sets first contact (SD-23). An opener `failed` hands over with reason `undeliverable` (SD-29). |
| `contacts[].profile.name` | Not stored. The name comes from the NDR. |
| Response | 200 once stored, before any turn runs |

**Send:** `POST https://graph.facebook.com/{WHATSAPP_API_VERSION}/{WHATSAPP_PHONE_NUMBER_ID}/messages` with `Authorization: Bearer <system-user token>`.

```jsonc
// free text: only inside the 24-hour window after the customer's last message
{ "messaging_product": "whatsapp", "recipient_type": "individual", "to": "91XXXXXXXXXX",
  "type": "text", "text": { "body": "…" } }
// template: the opener, the reminder, and anything sent while the window is closed
{ "messaging_product": "whatsapp", "to": "91XXXXXXXXXX", "type": "template",
  "template": { "name": "ndr_opener_not_reachable", "language": { "code": "hi" },
                "components": [ { "type": "body",
                                  "parameters": [ { "type": "text", "text": "<brand>" },
                                                  { "type": "text", "text": "<item>" } ] } ] } }
// response
{ "messages": [ { "id": "wamid.…" } ] }
```

| Template | Used for | Languages | Parameters |
|---|---|---|---|
| `ndr_opener_<reason>` (one per reason code, 5) | Opener | English, Hindi (Devanagari), Tamil (Tamil script), Hinglish (Roman script, registered as its own template name under code `en`) [Prop] | brand, item name |
| `ndr_reminder` | The single reminder [SD-12] | Same 4 | brand |
| `ndr_desk_followup` | Desk message while the window is closed | Same 4 | brand |

- That is 7 templates in 4 languages, so 28 approvals. They are in the utility category, with no promise wording, drafted by us and reviewed by the NDR Desk Lead (SD-29, proposed). They need Meta's approval before the demo (Q16).
- Recipient: `to` is `91` followed by the 10-digit number [Asm]. Outside production, a number not in `WHATSAPP_RECIPIENT_ALLOWLIST` is refused by the gate with `Blocked(not_allowlisted)` (SD-28).
- Errors come back in the Graph API envelope `{"error": {"message", "type", "code", "error_subcode", "fbtrace_id"}}`.
  - 5xx and rate-limit errors are retried with backoff.
  - An authentication error raises alert `whatsapp_auth_failed` and stops sending.
  - Recipient errors (not on WhatsApp, window closed) mark the message `failed` with the code, which is then handled by F1 and F7.
  - The exact error codes are taken from Meta's documentation at build time (H9).

### 4.3 TMS webhook receiver

`POST /api/tms/webhook`. The body is `ndr.created`. Its exact shape and how it is authenticated are unknown (ARCHITECTURE.md Q10). The receiver accepts any JSON, logs only the event type and the `ndr_id` if one is present, triggers an early poll tick, and returns **202**. It never creates an NDR itself: polling is the source of truth [Arch].

### 4.4 Console API

| Method and path | Purpose | Request | Response and errors |
|---|---|---|---|
| `POST /api/auth/login` | Log in | `{username, password}` | 204 and a session cookie (`HttpOnly; Secure; SameSite=Strict`). 401 `BAD_CREDENTIALS`. Login attempts are rate-limited. |
| `POST /api/auth/logout` | Log out | — | 204 |
| `GET /api/auth/me` | Current user | — | `{username, role: "desk" \| "ops_lead"}` |
| `GET /api/conversations` | Live list | Filters `state, outcome, reason_code, brand, language, mode, needs_ops, is_new, assigned_to, q` (AWB or NDR id), plus `cursor, limit` | `{items: [ConversationSummary], next_cursor}` |
| `GET /api/conversations/{id}` | Conversation view | — | `ConversationDetail` |
| `GET /api/shipments/{awb}/timeline` | Shipment timeline | `cursor, limit` | `{items: [TimelineEvent], next_cursor}` |
| `POST /api/conversations/{id}/takeover` | Take over | `If-Match: <version>` | 200 `{mode, assigned_to, version}`. 409 `TAKEN_BY_OTHER` or `VERSION_CONFLICT`. |
| `POST /api/conversations/{id}/handback` | Hand back to the agent | — | 200. 403 if not assigned to you (an ops lead can force it, SD-24). |
| `POST /api/conversations/{id}/messages` | Desk reply | `{text}` | 201 `Message`. 403 `NOT_ASSIGNED`. 409 `OPTED_OUT`. 409 `WINDOW_CLOSED` (send `{"template": "ndr_desk_followup"}` instead). 422 `GUARDRAIL_BLOCKED` (SD-24). |
| `POST /api/conversations/{id}/actions` | Desk write | `{action: "reattempt" \| "address" \| "prepaid" \| "rto" \| "opt_out", payload}` | 202 `{write_id, status}`. 422 `VALIDATION_FAILED` (with field reasons). 409 `LEDGER_REFUSED` (with reason `ALREADY_BOOKED`, `AFTER_RTO` or `DUPLICATE`). |
| `POST /api/conversations/{id}/ops-resolved` | Clear an ops-queue item | `{note}` | 200 |
| `POST /api/conversations/{id}/demo-recipient` | Assign a demo number (outside production only, SD-28) | `{number}` | 200, and the opener goes out. 403 `PRODUCTION`. 422 `NOT_ALLOWLISTED`. 409 `NUMBER_IN_USE` (one active conversation per demo number, so replies route without ambiguity). |
| `GET /api/metrics` | Metrics | `from, to, brand` | `Metrics` |
| `GET /api/alerts` | Health alerts | — | `[{kind, since, detail}]`. Kinds include `feed_order_violation`, `sweep_cycle_overrun`, `worker_stale`, `writes_failed`, `tms_validation_mismatch`, `whatsapp_auth_failed`, `whatsapp_token_expiring`. |
| `GET /api/stream` | SSE | `Last-Event-ID` | §4.5 |

**Main schemas**, shown in short form:

```jsonc
ConversationSummary {
  id, ndr_id, awb, brand, reason_code, channel: "whatsapp"|"eval",
  language: "en"|"hinglish"|"hi"|"ta"|null,
  state, mode: "agent"|"human", assigned_to: string|null,
  outcome: string|null, needs_ops: bool, needs_ops_reason: string|null,
  is_new: bool, deadline_at, first_contact_at|null, last_message_at|null,
  window_open_until|null,           // WhatsApp 24-hour window
  cost_inr: number|null,            // null until unit prices are set (Q1)
  version: int, updated_at
}
ConversationDetail = ConversationSummary + {
  customer: { name, phone, preferred_language, opted_out },   // raw, console only [Arch A5]
  ndr: { attempt_no, attempted_at, courier_remark, payment_mode, cod_amount, address, items },
  messages: [Message], writes: [WriteAction], pending_details: object, tries: object
}
Message { id, direction: "in"|"out", author: "customer"|"agent"|"human"|"system",
          text, language, kind: "opener"|"reply"|"reminder"|"stop_confirm"|"handover"|"human",
          delivery: "queued"|"sent"|"delivered"|"read"|"failed"|"blocked"|"awaiting_pickup", at }
WriteAction { id, action, payload, status, reject_code|null, attempts,
              source: "agent"|"human", created_at, settled_at|null }
TimelineEvent { id, awb, type, source: "ingestion"|"agent"|"human"|"tms"|"system", at, details }  // details masked
```

**Metrics**, with definitions from requirements §2.1:

```jsonc
Metrics {
  window: {from, to}, brand: string|null,
  attempted,                 // conversations started (§2.1)
  contacted,                 // opener delivered (SD-23)
  replied, resolved,         // resolved: terminal outcome other than handed_over (SD-23)
  rescued,                   // rescued_* outcomes [SD-01]
  reattempt_success_rate,    // rescued ÷ attempted [SD-02, SD-03]
  by_outcome: {rto, opted_out, abuse_closed, handed_over, closed_in_tms, ...},
  time_to_first_contact: { new_ndrs: {p50, p90, within_30_min_pct}, backlog: {p50} },  // [SD-06]
  time_to_resolve: {p50, p90, from_failed_attempt_p50}, // from first contact (SD-23)
  cost: { currency: "INR", prices_configured: bool,   // false until Q1 is answered
          total, rescued_cost, non_rescued_cost,
          avg_cost_per_attempt, effective_cost_per_rescue }   // §2.1, target ≤ ₹10
}
```

### 4.5 Server-Sent Events (`GET /api/stream`)

| Event | Data (ids and status only) | Client action |
|---|---|---|
| `conversation.updated` | `{id, version, state, mode, outcome, needs_ops, last_message_at}` | Update the row. Refetch the detail if it is open. |
| `message.created` | `{conversation_id, message_id, direction, author}` | Fetch the message if the view is open |
| `write.updated` | `{conversation_id, write_id, action, status}` | Update the write badge |
| `alert.raised` / `alert.cleared` | `{kind}` | Banner |
| `resync` | `{}` | Reload the list |

Each event carries an `id:` from a monotonic sequence. A heartbeat comment goes out every 20 s so proxies keep the connection open.

### 4.6 Health

- `GET /healthz`: 200 while the process is up.
- `GET /readyz`: 200 when the database is reachable and migrations are applied. The body includes `worker_heartbeat_age_s`.

### 4.7 TMS API as consumed

All calls go through the TMS client (I1). Errors come back as `{"error": {"code", "message"}}` [Obs].

| Our method | TMS call | Class | Success [Obs] | Errors seen [Obs], then our handling |
|---|---|---|---|---|
| `list_ndr(status, page)` | `GET /v1/ndr?status=&page=&per_page=50` | P1 cursor poll, P2 sweep | `{data[], page, per_page, total, next_page}` | 5xx retry. 429 shared block. |
| `find_ndr(awb)` | `GET /v1/ndr?awb=` | P1 | One item with its own `status` | Empty: `NDR_NOT_FOUND` |
| `get_shipment(awb)` | `GET /v1/shipments/{awb}` | P0 inside a turn, P3 in the background | `{awb, brand, status, payment_mode, cod_amount, address, next_attempt, opted_out, timeline[{at, event, detail}]}` | 5xx retry (6–14% of reads, all recovered within 3 retries) |
| `check_pincode(pin)` | `GET /v1/pincodes/{pin}` | P0 | `{pincode, valid, serviceable}` | Non-numeric input gives 404 "No such route", so the code format check runs first and only 6-digit values are sent. |
| `reattempt(awb, {date, slot, note})` | `POST …/reattempt` | P0 | Shipment snapshot, `REATTEMPT_SCHEDULED`. The NDR leaves the open feed. | 422 `BAD_DATE`, `BAD_SLOT`: `rejected`, ask again, alert `tms_validation_mismatch`. 409 `OPTED_OUT`: `rejected`, flag ops. |
| `update_address(awb, {line1, landmark, city, pincode})` | `POST …/address` | P0 | Snapshot with line1 masked. Status stays `NDR`. The NDR **stays open**. | 422 `BAD_PINCODE`, `NOT_SERVICEABLE`: `rejected`, ask again |
| `switch_prepaid(awb)` | `POST …/payment-mode {"mode":"prepaid"}` | P0 | `PREPAID_PENDING`, `payment_link` set. The NDR **stays open**. | — |
| `rto(awb, {reason})` | `POST …/rto` | P0 | `RTO_CONFIRMED` | 409 `OPTED_OUT` when the opt-out came first, so the order must be RTO then opt-out [SD-08] |
| `opt_out(awb)` | `POST …/opt-out {}` | P0 | `opted_out: true`. A booked slot is **not** cancelled. | — |
| `register_webhook(url)` | `POST /v1/webhooks` | Set-up only | — | — |
| `create_test_ndr(...)` | `POST /v1/sandbox/ndr` | Tests only | New AWB. Any `awb` we send is ignored [Obs]. | — |

General rules:
- Every write sends `Idempotency-Key` (§4.10). A repeated key returns the stored response with `idempotent-replay: true` [Obs 20/20].
- Timeouts are 3 s to connect and 10 s to read [Prop].
- Any other 4xx (400, 401, 403, 404) is `rejected` and raises an alert. On a grader's key, a 401 becomes `TMS_KEY_REJECTED`.

### 4.8 LLM gateway

Contract: `understand(input: UnderstandInput) -> Understanding | GatewayError`. One task, one schema. The LLM never writes text that goes to the customer as-is in v1. Replies come from templates (T10). A `phrase_reply` task is reserved for later: it would always pass the guardrail and fall back to a template.

```jsonc
UnderstandInput {
  message: MaskedText,                 // only the masker can create this type (I2)
  recent_turns: [MaskedText],          // last 4 at most
  flow: "reschedule"|"prepaid"|"refusal"|"cancel"|"generic",
  state: "OPENED"|"REMINDED"|"COLLECTING"|"CONFIRMING",
  expecting: ["day","slot"] | ["acceptance"] | ["reason"] | ["yes_no"],
  language_hint: "en"|"hinglish"|"hi"|"ta"|null
}
Understanding {                         // checked against the schema. Anything else is invalid.
  language: "en"|"hinglish"|"hi"|"ta",
  intent: "schedule"|"confirm_yes"|"confirm_no"|"accept_prepaid"|"decline_prepaid"
        | "give_reason"|"cancel_order"|"not_ordered"|"discount_or_refund"
        | "change_booking"|"off_topic"|"abuse"|"stop"|"unclear",
  schedule: { day: {kind:"relative", offset_days:int}
                 | {kind:"weekday", weekday:"mon".."sun"}
                 | {kind:"calendar", day:int, month:int} | null,
              slot: "morning"|"afternoon"|"evening"|null,
              clock_time: "HH:MM"|null } | null,         // code maps a clock time to a slot (H4)
  refusal_reason: "not_ordered"|"not_home"|"address_wrong"|"no_cash"|"changed_mind"|"other"|null,
  confidence: number                    // 0..1. Below 0.5 is treated as "unclear" [Prop].
}
```

- **The LLM returns the expression ("+2 days", "Friday"), and code resolves the date** [Req §9, Arch].
- No address task exists. Address text is parsed by code [Arch §5.3].
- The `stop` and `abuse` intents are backups only. The code rules run first.
- Validation: enums, ranges, and a check that every placeholder in the output exists in the placeholder map.
- Each call writes a cost record: `{model, input_tokens, output_tokens, cached_tokens, latency_ms, cost_inr|null}`.

### 4.9 Internal module ports

The signatures below are pseudo-code and don't depend on a language.

```text
TurnService
  start(ndr_ref, channel: "whatsapp"|"eval", deadline) -> TurnResult
  handle_inbound(conversation_id, inbound_message_id, deadline) -> TurnResult
  on_timer(conversation_id, kind: "reminder"|"handover") -> TurnResult
  desk_action(conversation_id, user, action, payload) -> WriteHandle
TurnResult { outbound: [Message], writes: [WriteStatus], state_after, outcome|null }

Understanding
  detect_script(text) -> "latin"|"devanagari"|"tamil"|"mixed"
  rules(text, state, language) -> Stop | Abuse | YesNo(yes|no) | NeedsLLM
  mask(text, known: ContactPII) -> (MaskedText, PlaceholderMap)   // the map never leaves the process

DomainRules
  resolve_day(expr, slot, now) -> {date, slot} | Rejected(reason: "past"|"beyond_window"|"sunday"|"slot_passed"|"ambiguous")
      // today_ist ≤ date ≤ today_ist + 3, not a Sunday. Weekday = the next one on or after today.
      // A rejection gives the nearest valid options for the reply.
  parse_address(raw_text, language, draft) -> AddressDraft{line1?, landmark?, pincode?, city?, missing[]}
      // landmark markers: "near", "opp", "behind", "ke paas", "ke saamne", Tamil "அருகில்" …
  check_pincode(raw) -> BadFormat | Serviceable | NotServiceable
      // digits normalised (Devanagari and Tamil numerals, spaces), then ^[1-9][0-9]{5}$, then TMS (cached)
  brand(brand_name) -> BrandConfig{tone, languages[], allowed_actions[], ops_contact}

ReplyComposer
  compose(template_id, language, params, tone) -> OutboundText
  guard(text, language, is_template) -> Pass | Block(reason)
      // templates are reviewed in advance and skip the lexicon check
      // ("we can't offer a discount" would trip it) but still get the
      // placeholder and script checks

OutboundGate
  send(conversation_id, OutboundText, author, kind) -> Sent | Blocked(reason: "opted_out"|"human_mode"|"reminder_already_sent"|"not_allowlisted"|"window_closed")

ChannelAdapter  (whatsapp | eval)
  send(recipient, Text{body} | Template{name, language_code, params[]}) -> {external_id|null} | ChannelError(retryable, code)
  parse(raw_webhook) -> [Inbound{sender, external_message_id, text, reply_to|null} | Status{external_message_id, status, error|null}] | Ignore

WriteBack
  request(conversation_id, action, payload, source) -> WriteHandle | Refused(reason)
  execute(write_id, deadline, priority) -> Confirmed | Reconciled | Rejected(code) | Pending

TmsClient(key_ref)        // our key: limiter shared through PostgreSQL. Grader key: memory bucket.
  (methods in §4.7, each takes a priority class and a deadline)

Recorder
  timeline(awb, type, source, masked_details)
  cost(conversation_id, component, units, cost_inr|null)
  notify(event)           // after commit
```

### 4.10 Idempotency key

```text
key          = "ndr1:" + conversation_id + ":" + action + ":" + payload_hash
payload_hash = first 16 hex characters of SHA-256(canonical_json(payload))
canonical    = keys sorted, no whitespace, strings NFC-normalised, no time-dependent fields
```

- The `note` on a re-attempt comes from a fixed template, with no timestamp, so a retry builds the same hash.
- The key is about 60 characters. The TMS's maximum key length is unknown (H6).
- Agent and desk writes derive the key the same way. An identical payload therefore collapses into one TMS effect, and the ledger refuses a different payload (L1).
- Why the payload is in the key: the TMS replays the first response for a reused key even when the payload differs [Arch §4.3].

### 4.11 Rate-limiter contract

`admit(key_ref, class, deadline) -> Admitted | WaitUntil(t) | DeadlineExceeded`

- The window is a fixed clock minute [Arch assumption]. For our own key, one row per (key label, minute) in PostgreSQL holds the request count and a shared `blocked_until`.
- A request is admitted if `now ≥ blocked_until` and the count is below that class's **ceiling**. The check is one atomic `UPDATE … WHERE used < ceiling RETURNING`.
- 5xx responses count against the window [Arch]. A 429 sets `blocked_until = now + Retry-After` for every process.
- A grader's key uses the same algorithm in memory [Arch §4.5].

| Class | Used for | Ceiling (total used in the minute) [Prop, configurable] | Expected use at pilot scale |
|---|---|---|---|
| **P0** | Writes, and reads that block a customer reply (pincode check, in-turn reconciliation) | 27 | Under 1 a minute on average, in bursts |
| **P1** | First-contact work: cursor poll, eval-start lookup | 20 | About 2 a minute |
| **P2** | Rolling sweep, forced full sweep | 12 | About 3 a minute |
| **P3** | Background reconciliation reads | 8 | About 0 |

Ceilings stop below 30 to leave a margin for clock skew between us and the TMS's window. P0 always keeps at least 7 slots a minute, and in practice about 22.

### 4.12 Timeline event types

`NDR_INGESTED`, `START_LINK_ISSUED`, `CHANNEL_LINKED`, `CONVERSATION_OPENED`, `MESSAGE_IN`, `MESSAGE_OUT`, `MESSAGE_BLOCKED`, `LLM_CALL`, `INTENT`, `VALIDATION_FAILED`, `CONFIRM_REQUESTED`, `CONFIRMED`, `WRITE_REQUESTED`, `WRITE_ATTEMPT`, `WRITE_CONFIRMED`, `WRITE_REPLAYED`, `WRITE_REJECTED`, `WRITE_RECONCILED`, `WRITE_FAILED`, `REMINDER_SENT`, `HANDED_OVER`, `TAKEOVER`, `HANDBACK`, `OPTED_OUT`, `ABUSE_FLAGGED`, `GUARDRAIL_TRIPPED`, `NDR_CLOSED_IN_TMS`, `CONVERSATION_CLOSED`. Each event has `source` and masked `details` (I6).

### 4.13 Configuration (planned environment variables)

Each variable is added to `.env.example`, with a comment and a placeholder, in the same change that first uses it [CLAUDE.md §1]. None is added by this HLD.

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV`, `DATABASE_URL`, `LLM_API_KEY` | Already in `.env.example` | — |
| `TMS_BASE_URL`, `TMS_API_KEY` | Our TMS tenant | — |
| `WHATSAPP_ACCESS_TOKEN` | System-user token from onboarding step 5 [SD-16] | — |
| `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID` | Sending number, and the account that holds the templates | — |
| `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN` | Webhook signature check, and the set-up handshake | — |
| `WHATSAPP_API_VERSION` | Graph API version | `v23.0` (from the onboarding guide) |
| `WHATSAPP_TOKEN_EXPIRES_AT` | Optional. Raises `whatsapp_token_expiring` 7 days before (the onboarding token lasts 60 days) | unset |
| `WHATSAPP_RECIPIENT_ALLOWLIST` | Demo numbers allowed outside production [SD-28] | empty: nothing is sent |
| `EVAL_HOOKS_ENABLED` | Eval hooks on or off [Req §10.2] | `false` |
| `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY` | Live waits [SD-12] | `12h`, `12h` |
| `EVAL_NO_REPLY_DELAY` | Both waits for conversations started through the eval hooks [SD-12], T17 | `5m` |
| `EVAL_TURN_TIME_LIMIT` | Deadline for an eval turn [Arch §4.5] | `35s` |
| `POLL_INTERVAL`, `SWEEP_TARGET_CYCLE` | Ingestion [Arch §6] | `60s`, `15m` |
| `RATE_CEILING_P0` … `RATE_CEILING_P3` | §4.11 | 27, 20, 12, 8 |
| `LLM_MODEL` | Model choice, settled by G1 [Arch §11] | TBD |
| `PRICE_LLM_INPUT_PER_MTOK`, `PRICE_LLM_OUTPUT_PER_MTOK`, `PRICE_MESSAGE` | Cost meter (Q1) | unset: costs show as null |
| `SESSION_SECRET`, `PII_ENCRYPTION_KEY` | Console sessions, encryption at rest | — |

The ops contact shown to customers lives in brand config, not in an environment variable (SD-22).

---

## 5. Non-Functional Requirements

### 5.1 Targets

| Requirement | Target | Approach |
|---|---|---|
| First contact, new NDRs | ≤ 30 min from the failed attempt [Req, SD-06]. Design budget: ≤ 3 min when the cursor poll finds the NDR, ≤ 16 min when only the sweep finds it (§5.2). | 60 s poll. First contact needs no TMS call. Job priority by deadline. First contact = opener delivered (SD-23). |
| Eval turn | Returns only after its writes are settled [Req]. Hard limit 35 s [Arch]. p95 ≤ 8 s when there is no 429 [Prop]. | Inline execution. Keyword rules for yes/no and STOP skip the LLM. P0 budget. |
| Live reply time | p95 ≤ 10 s from webhook to reply sent [Prop] | Job runner woken by `NOTIFY` |
| TMS rate | ≤ 30 req/min/key including retries. No 429s of our own making in steady state. | Ceilings in §4.11, shared window, shared `Retry-After` |
| No double booking | 0 [Req] | Ledger L1–L2, derived key, replay, reconciliation, read before late retries. Fault-injecting fake TMS in CI. |
| Write durability | No confirmed customer outcome lost to a crash | Outbox row in the same transaction as `CONFIRMING → WRITING`. Pending writes resume on start [Arch §8]. |
| Opt-out | 0 messages after the STOP confirmation [Req] | Suppression in the STOP transaction. The gate reads fresh on every send (I3). |
| No false promises | 0 [Req] | Reviewed templates, guardrail lexicon in 4 languages, tests on the 17 gold `no_promise` samples plus paraphrases |
| PII | 0 raw PII in prompts or logs [Req, SD-05] | `MaskedText` type (I2), allow-list logging (I8). A CI canary seeds fake PII and fails the build if it shows up in a captured prompt or log. |
| Outcome accuracy | ≥ 90% on the 300 gold samples overall, and 100% on `opt_out`, `no_promise` and `close_politely` [Prop internal target] | G1 harness. A paraphrase set for the address parser [Arch §5.3]. |
| Cost | ≤ ₹10 effective cost per rescue [Req] | At most 1 LLM call per customer turn, about 1 per conversation in practice (§5.3). Templates. The cost meter is checked in G1 once prices are known (Q1). |
| Language | Reply in the customer's language and script [Req, B3] | Script detection, templates per language, script check in the guardrail. Brand language limits: SD-25. |
| Availability | TBD (Q12). Pilot proposal: an alert within 2 min of the worker or poller stopping [Prop]. | Heartbeats and `/readyz` |
| Recoverability | A restart resumes every live conversation, timer and write. Eval conversations caught mid-turn are the stated exception [Arch §8]. RPO comes from managed PostgreSQL backups (TBD). | All state in PostgreSQL |
| Observability | Every turn can be traced by `conversation_id`. Dashboards for limiter use per class, 429s, 5xx, write outcomes, LLM latency and cost, sweep cycle time, ops-queue size. | Structured logs, the timeline, `/api/alerts` |
| Security | Console login with 2 roles. Eval hooks return 404 when off. WhatsApp webhook signature checked. Only allow-listed recipients outside production (SD-28). Secrets in env only. | §4.1, §4.2, §4.4 [Arch §7]. Data retention: SD-26. |
| Desk usability | Find any conversation by AWB in one search. Take over in one click. Live updates within about 2 s [Prop]. | Indexed filters, SSE |
| Testability | Every flow and interrupt covered by table-driven tests. TMS failures reproduced on demand. | Flow tables as data. Fake TMS. |

### 5.2 Budgets

**First contact for a new NDR** (pilot, cursor poll working):

| Step | Worst case |
|---|---|
| NDR shows up in the TMS feed after `attempted_at` | Unknown (H7) |
| Cursor poll finds it | ≤ 60 s, plus one window if P1 is starved (≤ 60 s) |
| Job claimed | ≤ 1 s (NOTIFY), 1 s fallback |
| Opener built (template, no LLM, no TMS) | < 1 s |
| Sent, and reported delivered by WhatsApp (or returned by the eval hook) | Seconds [Asm] |
| **Total, excluding the TMS lag** | **≤ about 3 min.** If the cursor misses it: ≤ about 16 min through the rolling sweep. |

**Eval turn (35 s)**: lease and load < 0.1 s. LLM 1–3 s plus one retry [Asm, depends on the model]. Pincode check < 1 s. Write < 1 s, plus retries with backoff (cap 8 s). One `Retry-After` wait of up to 33 s fits on its own [Obs]. Two of them do not, which is when the honest "confirming" reply applies.

### 5.3 10x scenario for critical paths

The pilot baseline is derived from the sandbox: 2,000 NDRs over 5 days, about **400 new NDRs a day per key** [Derived]. In the gold samples, 93% of customers reply, and there are about 1.7 customer turns per conversation (499 turns / 300) [Derived].

| Path | Pilot | 10x | Breaks? | Response |
|---|---|---|---|---|
| New NDR discovery (cursor poll) | about 2 req/min | about 2–3 req/min (≈ 2.8 new NDRs a minute fits in a page) | No | — |
| **Rolling sweep of the open feed** | about 2,000 open = 40 pages, about a 15 min cycle at 3 req/min | about 20,000 open = 400 pages. **About 130 min a cycle** at 3 req/min, and a 15 min cycle would need about 27 req/min. | **Yes. First to break.** The safety net for a missed NDR falls behind the 30-minute target. | Longer cycle only if Q15 confirms ids always rise. Otherwise more keys (Q11) or a `since`/sort filter (Q4). Alert when the cycle runs long. |
| **Start-up full sweep** | 40 requests, about 1.5–2 min | 400 requests, about 15–20 min of the whole budget | **Yes** | Full sweep on first boot only, or when forced. Restarts carry on from the stored cursor (T15, R2). |
| Open-feed growth from handled NDRs | Address and prepaid fixes leave the NDR open [Obs, SD-10, SD-11]. About 29% of conversations [Derived] means **about 115 a day** if the TMS never closes them. | About 1,150 a day | Grows over time even at pilot scale | Ask TMS Engineering (H5). The sweep cycle alert covers it. |
| Interactive TMS calls (P0) | About 1.3 per handled NDR, so about 0.4 a minute on average | About 4 a minute on average, about 12 at peak [Asm 3x peak] | No | Ceilings keep at least 7 a minute, about 22 in practice |
| LLM calls | About 400 a day (keyword rules catch yes/no and STOP, and address turns skip the LLM) | About 4,000 a day | No. Cost grows linearly. | Provider rate limits TBD with the model choice |
| Database rows | About 28 per conversation, so about 11k a day | About 110k a day, about 40M a year | No | Indexes on filters. Partition the timeline by month later. Prune rate windows older than a day. |
| Concurrent turns | A few | Tens (graders in parallel) | **Would**, if a lock held a database connection for a 35 s turn | Lease row with short transactions (T2) |
| Eval hooks across web processes | One web process | Scaling the web tier out | **Yes, for the eval hooks** (the key lives in one process's memory) | One web process, or sticky routing by `conversation_id` (T18, R4) |
| WhatsApp business-started conversations | About 400 openers a day | About 4,000 a day | **Possibly.** Meta caps how many customers a number can start conversations with per day, and the cap starts low and rises with use and quality. | Check the cap for our number during onboarding (Q16). Openers queue in deadline order when the cap is reached. Template cost grows linearly. |
| Console and SSE | 40 desk users | Same users, about 1 event a second | No | Events carry ids only. Keyset lists. |
| Ops queue | About 7% no-reply [Derived 21/300] plus other handovers, about 30–40 a day | About 300–400 a day for a 40-person desk | No | Queue size on the dashboard |

**Conclusion.** Writes, LLM, database and console scale linearly with plenty of room. Discovery does not, because it is tied to the 30 req/min key limit and to the size of the open feed. That is the scaling question to take to TMS Engineering (Q4, Q11, Q15, H5).

---

## 6. Trade-offs & Alternatives

These are the decisions this HLD adds. The approved architecture-level decisions are in ARCHITECTURE.md §12 and are not repeated here. Entries marked † get the five-question analysis in §6.1.

| # | Decision | Chosen | Alternative | Rationale |
|---|---|---|---|---|
| T1 | How a turn runs | One `TurnService`. Eval turns run inline in the web process. WhatsApp turns run as a job in the worker. | WhatsApp turn inline in the webhook request. Everything through the job queue, with eval waiting on a job. | Graded and live behaviour share one code path. The webhook replies quickly. The eval hooks must be synchronous anyway. |
| T2 † | Serialising each conversation | A lease row (`lease_owner`, `lease_until` = 60 s) with a fencing-token check on commit. Short transactions. | Session advisory lock. `SELECT FOR UPDATE` in a long transaction. An in-process mutex. | An advisory lock or a long transaction holds a pooled connection for the whole turn, up to 35 s. Parallel grader turns would use up the pool. A mutex doesn't work across processes. Cost: a crashed turn blocks its conversation for up to 60 s. |
| T3 | Gate checks | Fresh read of mode and opt-out on every send | Trust the state read at the start of the turn | Closes the race where a takeover or STOP lands mid-turn. One indexed read per message. |
| T4 | Timers | Guard on fire, no cancellation | Cancel or delete the job when the customer replies | A cancellation that never happens can't cause a bug. Cost: a few jobs run and do nothing. |
| T5 † | Running a write | Inline first within the turn's deadline. The outbox is the durable record. The worker retries live writes. Eval writes get no background retry. | Always asynchronous through the worker | Graders check TMS state right after the turn. A live customer hears "booked" straight away. |
| T6 † | Write statuses | Add `rejected`. The ledger counts only active or successful writes. | Treat a 4xx as `failed` | After a 422 the customer must be able to give a corrected value. That is a new payload and a new key, and the ledger has to allow it. |
| T7 | Key derivation | Conversation, action and a SHA-256 of the canonical payload. Fixed note text. | A random UUID stored on the outbox row | If two outbox rows are ever created for one outcome, the TMS collapses them. Required by Arch §4.3. Risk: a field that changes between retries. The canonical form and fixed note remove it. |
| T8 | Late retries | Read shipment state before any retry more than 30 min after the first attempt | Retry blindly with the same key | How long the TMS keeps a key is unknown [Arch A4]. If it has forgotten the key, a blind retry could book twice. |
| T9 | PII boundary | `MaskedText` type, allow-list logging, CI canary | A masking convention plus a regex log filter | A leak shows up as a type error or a failed test, not in a review. |
| T10 | Replies and guardrail | Templates only in v1. The guardrail skips the lexicon for reviewed templates and runs on all other text, desk messages included (SD-24). | LLM phrasing for some turns now. Guardrail on every text. | Cost, safety, correct native script. A template that refuses a discount would trip the lexicon. Trade-off: replies sound stiffer. |
| T11 | Live updates | `LISTEN/NOTIFY` with ids only, then SSE, with `resync` | The web process polls the database. Redis pub/sub. WebSockets. | Gets worker changes to the web process with no new service. No PII on the notification channel. 8 kB payload limit is plenty for ids. |
| T12 | Error format | Same envelope as the TMS | RFC 9457 problem+json | One error shape across our API and the TMS. The console only needs `code`. |
| T13 | Console pagination | Keyset cursor | Offset | Stable while new rows keep arriving |
| T14 | New versus backlog | `is_new` = first seen after the baseline sweep, which is recorded once in poll state | NDR older than 30 min when found = backlog | The age rule would label a late-found new NDR as backlog and hide exactly the misses the metric is for [SD-06]. |
| T15 † | Start-up sweep | Full sweep on first boot or when forced. Otherwise carry on from the stored cursor plus the rolling sweep. | Full sweep on every start-up [Arch §6] | At 10x a full sweep costs 400 requests, 15 min or more of budget, on every deploy. Proposed as refinement R2. |
| T16 | Eval start called twice | Return the existing active conversation | Always start a new one | Avoids a double opener and conflicting write paths if a grader retries. Open question H2. |
| T17 | No-reply delays | Chosen per conversation: eval-started ones use `EVAL_NO_REPLY_DELAY` | One switch for the whole environment | The public instance may serve graders and pilot customers at the same time [SD-12]. |
| T18 † | Eval key and process count | One web process, or sticky routing by `conversation_id` | Store the key encrypted with a time limit, so any process can serve the turn | Arch §4.5 decided memory only. This states what that implies. Async I/O lets one process serve many graders. |
| T19 | Message delivery | At least once: record as queued, send, mark sent | At most once | After a crash, a rare repeated message does less harm than a reply that never arrives. We assume the WhatsApp send call can't be made idempotent [Asm]. |
| T21 | Routing a reply when one phone has several active conversations | The message being replied to (`context.id`), else the most recent conversation, and a console flag | Ask the customer which order | `context.id` is precise when present. Asking costs a turn and confuses customers. Rare: it needs two open NDRs for one phone. |
| T22 | Keeping the demo off real numbers | Allow-list enforced in our gate (SD-28) | Rely on Meta's test-number limit | The test-number limit disappears when a real business number is registered. |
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
3. [Arch] two processes share the database. [Asm] small managed PostgreSQL plans allow a few dozen to about a hundred connections. No evidence on how many grader turns run in parallel.
4. With an advisory lock, 50 parallel turns pin 50 connections and the pool runs out. With a lease, a crash blocks one conversation for 60 s.
5. Easy to reverse: the lock sits behind one `acquire/release` port. We'd switch to advisory locks if the lease's edge cases (expiry while a slow write is in flight) cause trouble in testing. Those are limited by the 35 s deadline being shorter than the 60 s lease, and by idempotent writes.

**T5 and T6: inline-first writes, plus the `rejected` status**
1. "Return only after the agent finishes acting, incl. TMS write-back" [Req §10.2]. No double booking [Req]. Lost responses happen [Req].
2. Inline only, asynchronous only, or inline first with an outbox. For 4xx: `failed` or `rejected`.
3. [Obs] 422 codes for bad date, slot and pincode. Replays 20 of 20. 0 lost responses in 40 sandbox writes, so the lost-response path is proven only with our fake TMS [Arch §4.5].
4. Under faults: retries use the same key, and the ledger stops duplicates. At 10x, writes stay well within P0.
5. Hard to change later, because the status model is in the schema and the metrics. That is why it is fixed now.

**T15: full sweep on first boot only**
1. The start-up sweep costs budget on every deploy and gets worse as the open feed grows (H5).
2. Every start-up, first boot only, or never (cursor plus rolling sweep from day one).
3. [Arch §6] 40 requests and about 80–110 s at pilot scale. [Derived] about 400 at 10x.
4. The risk is NDRs added during downtime. The cursor poll finds them if ids rise; if not, the count check forces a sweep and the rolling sweep finds them within one cycle.
5. A one-line config change. We'd go back to every start-up if the order check ever fires in production (Q15).

**T18: eval hooks need one web process**
1. The grader's key is in memory only [Arch §4.5, owner-approved].
2. One process, sticky routing, or store the key encrypted with a time limit (this would reopen the owner's decision).
3. [Arch] the deployment is one web and one worker process.
4. Breaks only when the web tier scales out, which the pilot doesn't need.
5. Easy to reverse. Sticky routing is a load-balancer setting.

---

## 7. Open Questions

New questions from this HLD (H-numbers), plus pointers to the ones still open in ARCHITECTURE.md §14 and to the stakeholder entries.

| # | Question | Owner | Blocks | Proposal |
|---|---|---|---|---|
| H1 | How does a grader see a reminder or handover the agent sends on its own? (ARCHITECTURE.md Q13, still open in SD-12) | Project owner (hackathon) | Eval adapter | Queue such messages and put them first in the next `…/messages` response. Also show them in the console. |
| H2 | Should a repeated eval start for the same AWB return the existing conversation or start a new one? | Project owner (hackathon) | §4.1 | Return the existing one (T16) |
| H3 | Does the chosen host's proxy allow requests of 40 s or longer? (part of Q12) | Project owner | Eval timing | Check before choosing the host |
| H4 | How do clock times ("5 baje") map to the morning, afternoon and evening slots? | TMS Engineering | `resolve_day` | Assumed: before 12:00 morning, 12:00–16:00 afternoon, after 16:00 evening. Confirm-back catches mistakes. |
| H5 | Do NDRs that stay open after an address update or prepaid switch ever close in the TMS, and when? | TMS Engineering | Sweep cost (§5.3) | Ask. Monitor the sweep cycle time. |
| H6 | How long does the TMS keep an `Idempotency-Key`, and how long may a key be? (extends Arch A4) | TMS Engineering | T8 threshold, §4.10 | 30 min threshold until we know |
| H7 | How long after `attempted_at` does an NDR appear in the feed? | TMS Engineering | First-contact budget | Measure on sandbox NDRs we create |
| H8 | Does the TMS enforce the no-Sunday rule? (untested in the sandbox) | — (one sandbox call) | Alert noise only. We enforce it in code either way. | Test on a day whose window includes a Sunday |
| H9 | WhatsApp details to confirm in Meta's docs: webhook retry and ordering behaviour, the error codes for "not on WhatsApp" and "window closed", and send rate limits | — (check the docs) | §4.2, T1 | Check before build. The design already replies to the webhook at once and dedupes. |
| H12 | The onboarding guide mentions business-scoped user IDs (BSUIDs). Can a webhook arrive with a BSUID and no phone number? If so, routing by phone hash needs a BSUID mapping. | — (check the docs) | F2 stage 1 | Store the BSUID when present. Route by phone until the docs say otherwise. |
| H10 | Names typed in Devanagari or Tamil when the NDR has the name only in Latin script | — (testing) | Masker recall | Transliteration variants plus the CI canary. Record it as a known limit if recall is low. |
| H11 | Will the TMS accept an address whose city doesn't match the new pincode? | TMS Engineering | T20 | Test in the sandbox |
| SD-21 to SD-26 | Decided on 2026-12-24 (recommendations accepted; SD-23 without its Telegram part) | — | — | See `STAKEHOLDERS_SIMULATION.md` |
| SD-27, SD-28 | Decided on 2026-12-24: pilot customers are treated as opted in at checkout; outside production only allow-listed demo numbers (kept in `.env`) are messaged | — | — | See `STAKEHOLDERS_SIMULATION.md` |
| SD-29 | WhatsApp template wording and approval, and undeliverable openers | Client | §2.4, §3.1, §4.2 | Proposed |
| Q1, Q8, Q10, Q11, Q12, Q15, Q16 | Still open in ARCHITECTURE.md §14: unit prices; opt-out scope; TMS webhook authentication; production limits; hosting; id order; WhatsApp limits and template review time | See ARCHITECTURE.md | Cost meter, suppression scope, §4.3, §5.3 | — |

---

## 8. Refinements to ARCHITECTURE.md (applied 2026-12-24)

The project owner accepted these on 2026-12-24, and they are applied in ARCHITECTURE.md. R1 changed with the move to WhatsApp: the Telegram channel-binding entity was dropped, and the recipient and the 24-hour window became fields on Conversation.

| # | Section | Change |
|---|---|---|
| R1 | §5.1 data model | Add a **Job** entity (durable timers and work: kind, due time, status, attempts, lock), and **Process heartbeat**. On Conversation, also the channel, the recipient (a demo number outside production) and the 24-hour window. Add write status `rejected` with a reject code. On Conversation, add `version`, lease fields, `needs_ops` with a reason, a tries counter, and origin (`telegram`, `eval`). On Message, add `kind` and `delivery`. On Poll state, add `baseline_completed_at`. NDR key becomes (`tenant_ref`, `ndr_id`). |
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
1. **Separate evidence from assumption.** Every claim carries a label ([Obs], [Derived], [Asm] …). Single observations are marked as such (for example the `awb` filter, n=1, and 0 lost responses in 40 writes).
2. **Steelman the alternative.** Each choice in §6 names its strongest alternative and its own cost.
3. **No anchoring on the approved design.** Approved decisions were taken as given, but they were tested at 10x. The two weak spots found are recorded as refinements (R2, R4), not hidden.
4. **Watch for metrics that flatter.** Definitions were checked for ways they could make results look better than they are: the new-versus-backlog rule (T14), the effective cost including failed attempts (§2.1), and "resolved" not counting handovers (SD-23).
5. **Don't decide what stakeholders own.** Every customer-facing or policy question raised here went to `STAKEHOLDERS_SIMULATION.md` as *Proposed* (SD-21 to SD-26), and none was settled in this document. The project owner then decided them. Of SD-27 to SD-29, which came from the channel change, the project owner decided SD-27 and SD-28; SD-29 is proposed.
