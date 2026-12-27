# Architecture: Dellivery NDR Rescue Agent

**Status:** Approved by the project owner on 2026-12-25. On 2026-12-26 the high-level design (`docs/hld/HLD.md`) was merged into this file at the project owner's request; review of the merged version is TBD.

**What belongs here.** How the system is built and why: components, invariants, state machines, main flows, data model, targets and trade-offs. Each document has its own place:

| Document | Owns |
|---|---|
| [`PROJECT_REQUIREMENTS.md`](PROJECT_REQUIREMENTS.md) | What the system must do and why. Business decisions are recorded in [`STAKEHOLDERS_SIMULATION.md`](STAKEHOLDERS_SIMULATION.md) and cited as SD-xx. |
| `ARCHITECTURE.md` | The structure and the decisions that more than one module depends on. |
| [`docs/lld/`](docs/lld/README.md) | How each module does it: schemas, signatures, endpoints, error codes, algorithms, constants, configuration, tests. |

A lower document adds detail and does not repeat or change a decision made above it. If a fix or a lower document needs something different, the higher one is updated in the same change (`CLAUDE.md` §3).

---

## 1. System overview and approach

The system watches the Dellivery TMS for failed delivery attempts (NDRs). It contacts each customer in a web chat in their language, works out a fix (new slot, corrected address, prepaid switch, or a confirmed RTO), writes the outcome back to the TMS, and gives the NDR desk a live console with human takeover and metrics.

**Approach: a modular monolith around a deterministic conversation engine, with the LLM used only to understand messages.**

| Principle | What it means | Why |
|---|---|---|
| **Code decides, the LLM interprets** | A state machine owns what to ask, when to confirm, when to write and when to stop. The LLM only turns a masked message into a checked intent, and an unfamiliar reason code into one from a fixed list. | Confirm-before-write, STOP and no-promise rules must hold every time, and must be testable. Fewer LLM calls keep the cost down. |
| **Rules live in code, not only in prompts** | Dates, pincodes, opt-out, promises and PII masking are code paths the LLM cannot get around. | Requirements §4. |
| **Every TMS write is durable and idempotent** | A write is recorded first, sent with a stable key, retried, and checked against shipment state when the result is unclear. | The TMS returns random 5xx errors and loses responses to writes that succeeded. |
| **Polling is the source of truth** | The webhook only triggers an earlier poll. | The webhook drops events. |
| **One code path for graded and live traffic** | The eval hooks run the same turn as the web chat, only synchronously. | A passing grade then says something about the live system. |
| **One deployable, one database** | A web process and a worker process over PostgreSQL. No broker, no microservices. | The limit on throughput is the TMS rate limit (30 requests a minute per key), not our compute. |

---

## 2. Architecture diagram

### 2.1 Components and data flow

```mermaid
flowchart LR
  subgraph TMS["Dellivery TMS (external)"]
    FEED["NDR feed"]
    WHK["Webhook: ndr.created"]
    WAPI["Write APIs: reattempt, address,<br/>payment-mode, rto, opt-out"]
    PIN["Pincode serviceability"]
    SHIP["Shipment state + timeline"]
  end

  subgraph SVC["NDR Rescue service (single deployable)"]
    direction TB
    ING["Ingestion<br/>poller + webhook receiver"]
    SCHED["Scheduler<br/>SLA queue, reminders, escalation"]
    ORCH["Conversation orchestrator<br/>state machine per reason code"]
    NLU["Understanding<br/>language detection, PII masking,<br/>LLM intent + slot extraction"]
    RULES["Domain rules<br/>date resolver, pincode check,<br/>brand config"]
    COMP["Reply composer<br/>language templates, output guardrail"]
    GATE["Outbound gate<br/>opt-out, takeover mode"]
    WB["Write-back<br/>outbox, idempotency, reconciliation"]
    TC["TMS client<br/>shared per-key rate limiter, retry, pagination"]
    COST["Cost meter"]
    API["HTTP API<br/>console, customer chat, eval hooks"]
    RT["Realtime push (SSE)"]
  end

  DB[("PostgreSQL<br/>NDRs, conversations, messages,<br/>timeline, outbox, jobs, cost,<br/>poll state, rate-limit windows")]
  LLM["Hosted LLM<br/>(placeholders, no raw PII)"]
  CH["Customer web chat (browser)<br/>same frontend as the console"]
  CON["Ops console (browser)<br/>same frontend as the customer chat"]
  GRD["Graders / test clients"]
  EVH["Eval harness (G1, offline)"]

  FEED -->|poll| TC
  WHK -->|hint| ING
  TC --> ING
  ING --> DB
  ING --> SCHED
  SCHED --> ORCH
  CH -->|customer message| API
  API --> ORCH
  ORCH --> NLU
  NLU -->|masked prompt| LLM
  ORCH --> RULES
  RULES -->|pincode| TC
  ORCH --> WB
  WB --> TC
  TC --> WAPI
  TC --> PIN
  TC --> SHIP
  ORCH --> COMP
  COMP --> GATE
  GATE --> CH
  ORCH --> DB
  WB --> DB
  NLU --> COST
  COST --> DB
  DB --> RT
  RT --> CON
  CON -->|takeover, replies, filters| API
  GRD -->|"/api/eval/* (env flag)"| API
  EVH -->|replays 300 samples| API
```

### 2.2 Process placement

| Runs in | What |
|---|---|
| **Web process** (exactly one, T18) | HTTP API and sign-in, live updates, the frontend, eval turns and desk actions (inline), graders' keys, the check that the worker is alive and keeping up |
| **Worker process** | Poller (one at a time, by advisory lock), job runner (first contact, web chat turns, timers, sends, write retries; its slots are split into lanes, so no kind can starve the others), maintenance and recovery |
| **Both** | The domain core: orchestrator, understanding, domain rules, composer, gate, write-back, TMS client, recorder |

### 2.3 Invariants

Each invariant makes one component the only path to something, so a safety rule lives in one place that can be tested.

| # | Invariant |
|---|---|
| I1 | Only the **TMS client** sends requests to the TMS, and every request passes the rate limiter. |
| I2 | Only the **LLM gateway** calls the LLM, and it accepts only masked text, which only the PII masker can create. |
| I3 | Only the **outbound gate** sends to a customer. It reads opt-out and takeover state fresh, in the transaction that sends. |
| I4 | Only the **orchestrator** (`TurnService`) changes a conversation's state, and only while it holds that conversation's lease. |
| I5 | Only **write-back** creates write records or calls TMS write methods. Every write passes the ledger rules (§4.3). |
| I6 | The **timeline** is append-only and holds masked details only. |
| I7 | LLM output is **data, never a command**. Dates, pincodes, writes and promises are decided by code. |
| I8 | **Logs are deny-by-default.** Only allow-listed fields are written, never message text. |

Import rules, database constraints and tests enforce them ([LLD README](docs/lld/README.md) §1).

---

## 3. Components

| Component | Responsibility | Detail |
|---|---|---|
| **TMS client** | The only path to the TMS: rate limiting with priority classes, retries, pagination, idempotency header | [02](docs/lld/02-tms-client.md) |
| **Ingestion** | Polls the open feed, stores new NDRs once, sets the first-contact deadline, notices NDRs closed in the TMS | [03](docs/lld/03-ingestion.md) |
| **Scheduler** | Durable jobs and timers in PostgreSQL: first contact, reminder, handover, sends, write retries, recovery | [04](docs/lld/04-jobs-scheduler.md) |
| **Conversation orchestrator** | Runs one turn at a time per conversation, applies the state machine and flows, hands over to people | [05](docs/lld/05-conversation-engine.md) |
| **Understanding** | Detects language and script, catches STOP, abuse and callback requests in code, masks PII, calls the LLM for an intent | [06](docs/lld/06-understanding-llm.md) |
| **Domain rules** | Resolves dates, parses addresses, checks pincodes, applies brand config | [07](docs/lld/07-domain-rules.md) |
| **Write-back** | Turns a confirmed outcome into exactly one TMS effect | [08](docs/lld/08-write-back.md) |
| **Reply composer** | Builds every customer text from per-language templates and runs the no-promise guardrail | [09](docs/lld/09-customer-channels.md) |
| **Outbound gate** | The last check before a customer sees anything: opt-out, takeover, one reminder, channel limits, guardrail | [09](docs/lld/09-customer-channels.md) |
| **Channel adapters** | One provider-neutral interface; each provider declares what its platform allows. Built: web chat (SD-16) and eval. | [09](docs/lld/09-customer-channels.md) |
| **HTTP API and live updates** | Console, customer chat, TMS webhook and eval endpoints; pushes changes to browsers | [10](docs/lld/10-http-api.md) |
| **Frontend** | One React app with the ops console and the customer chat | [10](docs/lld/10-http-api.md) |
| **Recorder** | The only writer of the timeline, cost records, alerts and change notifications (the cost meter in the diagram) | [01](docs/lld/01-data-model.md) |
| **Eval harness (G1)** | Offline: replays the gold conversations, and scripted chats on a simulated TMS with 4,000 NDRs, through the real application against a fake TMS and scores them | [10](docs/lld/10-http-api.md) |

---

## 4. Key workflows

### 4.1 NDR ingestion to first contact

1. The poller reads new NDRs (§6.1). Each is stored once, with a first-contact deadline 30 minutes after the failed attempt.
2. In the same transaction it gets a conversation and a first-contact job. New NDRs go first, then the backlog, each in deadline order (SD-06).
3. The worker decides how to open. The TMS accepts any text as a reason code, so a code we don't know is read by the LLM together with the courier remark, both masked (SD-58):
   - One of our reasons: that reason's flow.
   - A reason the customer can't fix, such as a lost parcel: straight to the desk, without a message (SD-60).
   - Nothing clear, or the LLM fails: the general question (SD-59). First contact does not wait for the LLM to recover.
4. The worker posts the opener into the customer's chat inbox, in the preferred language, or in English when that is unknown (SD-14, SD-15, SD-58). This needs no TMS request, because the NDR already holds what the opener needs. A contact who has opted out gets no message.
5. First contact counts when the customer's chat screen receives the opener (SD-23). Nothing prompts the customer to open the chat (SD-16), so this time depends on them too.

### 4.2 Customer turn to confirmed write-back

```mermaid
sequenceDiagram
  autonumber
  participant C as Customer (web chat)
  participant O as Orchestrator
  participant N as Understanding
  participant L as LLM
  participant R as Domain rules
  participant W as Write-back
  participant T as TMS

  C->>O: "Main ghar pe nahi tha, parso subah theek hai"
  O->>N: message (+ conversation state)
  N->>N: check STOP and abuse in code, detect script, mask PII
  N->>L: masked text + state
  L-->>N: intent=schedule, day=+2, slot=morning
  N->>O: validated intent
  O->>R: resolve the date in IST, check the window
  R-->>O: concrete date, slot
  O->>C: confirm back (template, customer's language)
  C->>O: "Haan sahi hai" (matched in code, no LLM)
  O->>W: confirmed outcome, recorded with the state change
  W->>T: POST reattempt (Idempotency-Key)
  T-->>W: 200
  W->>O: confirmed
  O->>C: closing message
```

- A state change, the replies it produces and any write record are committed together; replies are sent after the commit. A crash cannot leave a state without its reply, or a confirmed outcome without its write.
- Web chat turns run in the worker, so the chat API answers at once.
- Every step goes on the per-shipment timeline.

### 4.3 Writing to the TMS

```mermaid
stateDiagram-v2
  [*] --> pending: confirmed outcome, ledger allows
  pending --> sent: attempt, same key
  sent --> sent: 5xx, timeout or 429, retry with the same key
  sent --> confirmed: 2xx, or a replay of the stored response
  sent --> rejected: 409 or 422, a definite no
  sent --> reconciled: shipment read shows the change
  sent --> pending: still unknown, retry later
  pending --> rejected: an RTO came first
  pending --> failed: retries used up, ops queue
  confirmed --> [*]
  reconciled --> [*]
  rejected --> [*]
  failed --> [*]
```

**Ledger rules**, checked in the transaction that requests the write, under a lock on the shipment:

| # | Rule |
|---|---|
| L1 | At most one active or successful write per NDR and action type. Rejected and failed writes do not count. A database index backs this up. |
| L2 | A booked re-attempt is final, for the agent and the desk (SD-13, SD-24). |
| L3 | After an RTO, only the opt-out may be written (SD-19, SD-20). Checked again just before each send, so a queued write cannot undo an RTO. |
| L4 | STOP writes only the opt-out. Writes already confirmed by the customer settle first, an RTO last (SD-41, SD-46). |
| L5 | Repeating an active write with the same payload returns that write and adds nothing. |
| L6 | The desk cannot send an RTO while a re-attempt for the shipment is pending. Once it is booked, it can (SD-53). |

**Lost responses.** A retry uses the same key, and the TMS replays its stored answer. If the result is still unknown, write-back reads the shipment to see whether the change is there. A late retry reads first, in case the TMS has forgotten the key (T8). A `rejected` write lets the conversation ask again and send a corrected value under a new key (T6, T7).

### 4.4 Conversation rules

```mermaid
stateDiagram-v2
  [*] --> NEW: NDR stored, or eval start
  NEW --> OPENED: opener posted
  NEW --> CLOSED: contact already opted out
  NEW --> HANDED_OVER: the customer can't fix the reason
  OPENED --> COLLECTING: reply
  OPENED --> CONFIRMING: reply, all details valid
  OPENED --> REMINDED: no reply
  REMINDED --> COLLECTING: reply
  REMINDED --> CONFIRMING: reply, all details valid
  REMINDED --> HANDED_OVER: still no reply
  COLLECTING --> COLLECTING: missing or invalid, ask again
  COLLECTING --> CONFIRMING: all details valid
  COLLECTING --> HANDED_OVER: tries used up
  CONFIRMING --> WRITING: customer says yes
  CONFIRMING --> COLLECTING: customer corrects or says no
  CONFIRMING --> HANDED_OVER: tries used up
  WRITING --> CLOSED: write applied
  WRITING --> COLLECTING: TMS rejected the value
  WRITING --> HANDED_OVER: write unresolved or failed
  HANDED_OVER --> COLLECTING: late reply
  HANDED_OVER --> CONFIRMING: late reply, a proposal was open
  HANDED_OVER --> CLOSED: desk marks it resolved
  CLOSED --> WRITING: prepaid switch after a booking (SD-54)
  CLOSED --> STOPPING: STOP after closing
  CLOSED --> COLLECTING: about the delivery, after an off-topic or abuse close
  OPENED --> STOPPING: STOP
  STOPPING --> CLOSED: opt-out settled
  CLOSED --> [*]
```

To keep the diagram readable, moves that apply to every open state are drawn once or left out: STOP leads to `STOPPING`, abuse, a third off-topic message in a row and an NDR closed in the TMS lead to `CLOSED`, and a callback request, a wrong number or a request the agent has no action for leads to `HANDED_OVER`. The exception is `WRITING`, where a write the customer confirmed is settled first.

**Flows.** Each reason starts one flow. A customer can move to another allowed fix.

| Flow | Starts for | Collects | TMS write | Outcome |
|---|---|---|---|---|
| **Reschedule** | `CUSTOMER_NOT_REACHABLE`, `FUTURE_DELIVERY_REQUESTED`, or a fix the brand does not allow | day, slot | re-attempt | `rescued_reattempt` |
| **Address** | `ADDRESS_ISSUE` | line1, landmark, serviceable pincode | address (SD-11) | `rescued_address` |
| **Prepaid** | `COD_NOT_READY` | acceptance | payment mode (SD-10) | `rescued_prepaid` |
| **Refusal** | `CUSTOMER_REFUSED` | the reason, then the fix that fits | that fix, or RTO | that fix's, or `rto` |
| **Cancel** | "not ordered", or any flow heading to RTO | an explicit yes (SD-04) | RTO | `rto` |
| **General** | A reason nobody could tell (SD-59) | whether the order is theirs and correct, then what they want | that fix, or RTO | that fix's, or `rto` |

Every flow confirms back before it writes. A declined fix leads to the other allowed fixes, with cancellation last. After 3 failed tries on one question the desk takes over (SD-22).

The general opener may reach a stranger, because the phone number can be wrong. It therefore shows the address without the house number, and in this flow "not my order" is never taken as a cancellation at once: the agent first asks whether the number is wrong or the order was never placed (SD-62).

**Interrupts**, checked before the flow. The first match wins:

| Interrupt | Found by | Result |
|---|---|---|
| **STOP** | Code, LLM as backup | Suppress the contact at once, confirm once, write the opt-out. Works in every state, also during a takeover (SD-32). |
| **Abuse** | Code, LLM as backup | Close politely, no write. After a booking or during a write, only flag it (SD-42). |
| **Callback request** | Code, LLM as backup | Hand over to the desk. Not an opt-out (SD-34). |
| **Wrong number** | LLM | Hand over to the desk, no write (SD-62). |
| **Other request about this delivery** | LLM | Hand over to the desk (SD-60). |
| **The customer has died** | LLM | One short kind message, then the desk. No write, and the agent says no more (SD-67). |
| **The parcel has already come** | LLM | Thank them and hand over to the desk, no write (SD-73). |
| **Somebody else writes** | LLM | They may book a new day only. Anything else goes to the desk (SD-66). |
| **Another language asked for** | LLM | Ask the question again in it (SD-71). |
| **Cancel, "not ordered"** | LLM, or code in the address flow | Confirm the cancellation, then RTO (SD-04). |
| **Discount or refund ask** | LLM, or code in the address flow | Decline, then offer the allowed options. |
| **Change after a booking** | LLM | The booking stands and the desk is told (SD-13). A prepaid switch is still made, confirmed first (SD-54). |
| **"Why was it not delivered?"** | LLM | If the reason is unknown, say so and offer a new delivery day. Never invent a reason (SD-62). |
| **Off-topic** | LLM | Steer back and ask the question again. The third in a row closes the chat politely, with the ops contact (SD-61). |

**Writing again.** After a hand-over the agent resumes when the customer replies (SD-22). The exceptions: a reason the customer can't fix and a wrong number stay with the desk (SD-63), as does a chat where the customer has died (SD-67), and an off-topic or abuse close is reopened only by a message about the delivery (SD-63, SD-76).

**Timers.** One reminder, then a handover to the desk; the waits are configurable (SD-12). They run from the opener, and again from each question the customer leaves unanswered after replying, with at most one reminder in a chat (SD-78). A reply does not cancel a timer: the timer checks its condition when it fires and does nothing if it no longer holds.

**Takeover.** `agent` or `human` mode is separate from the state. In `human` mode customer messages are stored and shown, and every agent message is blocked at the gate. Desk messages pass the same gate and guardrail, and desk writes the same ledger (SD-24).

### 4.5 Eval hooks (hackathon, behind an env flag)

The two endpoints are fixed by the hackathon (requirements §10.2). They run the turn of §4.2 inline in the web process, with these differences:

- **Time limit.** A turn has 35 s, enough for one `Retry-After` wait. A write still unresolved then is reported honestly ("we're confirming your booking") and goes to the ops queue, with no background retry.
- **The grader's key.** TMS calls use the caller's key, with its own rate-limit count in the web process's memory. The key is also stored encrypted until 7 days after the last eval call, so a restart does not end the conversation (DEV-032).
- **Waits.** Both no-reply waits are 5 minutes for conversations started through the hooks (SD-12). A reminder sent in between comes first in the next response.

---

## 5. Data architecture

### 5.1 Data model (conceptual)

Columns, constraints and indexes are in [LLD 01](docs/lld/01-data-model.md).

| Entity | Key fields | Notes |
|---|---|---|
| **NDR event** | tenant, ndr_id, awb, brand, reason code, attempt time, deadline, new or backlog, TMS status, handled by us | `TMS status` mirrors the TMS. `Handled by us` is set when we close its conversation (SD-55). |
| **Shipment** | awb, last known TMS status | A new failure is a new NDR and a separate case (SD-07). |
| **Customer contact** | phone and name (encrypted), phone hash, preferred language, opted out | Opt-out applies to the contact, not one shipment (Q8). |
| **Conversation** | NDR, channel, state, mode, language, assigned desk user, lease, tries, understood reason, needs-ops reason, outcome | At most one active per NDR. `Understood reason` is what the LLM made of an unfamiliar reason code; the raw code stays on the NDR event. |
| **Message** | conversation, direction, author, kind, text, delivery status | |
| **Write action** | conversation, action, payload (encrypted), idempotency key, source, status | The outbox and the ledger of §4.3. |
| **Timeline event** | awb, type, source, time, masked details | Append-only. |
| **Cost record** | conversation, model, token counts, cost in USD (lower and upper limit) | One per answered LLM call (SD-49). |
| **Job** | kind, conversation, due time, priority, status, attempts | The durable timers and queue. |
| **Brand config** | brand, tone, allowed actions, opener languages, ops contact | G2, SD-22, SD-25. |
| **Ops user**, **customer session** | role; phone hash, expiry | Sign-in for the console and the chat. |
| **Eval key** | conversation, the grader's key (encrypted), expiry | §4.5. |

Operational tables hold the poll position, feed records set aside as unusable (encrypted), rate-limit windows, heartbeats, alerts and cached pincode answers.

```mermaid
erDiagram
  SHIPMENT ||--o{ NDR_EVENT : has
  CUSTOMER_CONTACT ||--o{ NDR_EVENT : receives
  BRAND_CONFIG ||--o{ NDR_EVENT : governs
  NDR_EVENT ||--o| CONVERSATION : "rescued via"
  CONVERSATION ||--o{ MESSAGE : contains
  CONVERSATION ||--o{ WRITE_ACTION : produces
  CONVERSATION ||--o{ COST_RECORD : incurs
  CONVERSATION ||--o{ JOB : schedules
  CONVERSATION ||--o| EVAL_KEY : "keeps key"
  SHIPMENT ||--o{ TIMELINE_EVENT : records
  WRITE_ACTION ||--o{ TIMELINE_EVENT : logs
  OPS_USER ||--o{ CONVERSATION : "takes over"
  CUSTOMER_CONTACT ||--o{ CUSTOMER_SESSION : "signs in (by phone hash)"
```

### 5.2 Data ownership

- **The TMS owns** shipment state and NDR facts. We keep a copy, and read the TMS when unsure.
- **We own** conversations, messages, writes, the timeline, costs, brand config and the suppression list.
- **Metrics** are computed from our own tables, by the definitions in requirements §2.1, with pilot and eval traffic shown separately (SD-31). No metric depends on what happens after our write (SD-01).

### 5.3 PII flow

```mermaid
flowchart LR
  IN["Customer message<br/>(raw)"] --> DBR[("DB: raw text,<br/>access-controlled")]
  IN --> MASK["PII masker<br/>phone, name, pincode, address to placeholders"]
  MASK --> LLM["Hosted LLM"]
  LLM --> OUT["Structured intent<br/>(no free text)"]
  OUT --> HYD["Code decides; reply from a template<br/>filled with our own values"]
  HYD --> CUST["Reply to customer"]
  OUT --> LOGS["Logs + timeline<br/>(ids, codes, masked details)"]
```

| Data | Database | Logs and timeline | LLM prompt | Console | Customer chat |
|---|---|---|---|---|---|
| Phone, name | Encrypted, with a keyed hash of the phone for lookup | Never | Placeholder | Yes (A5) | No |
| Address, pincode | Encrypted | Never | Placeholder; nothing at all is sent while an address is being collected | Yes | In the confirm-back of their own address, and without the house number in the general opener (SD-59) |
| Message text | Plain text, access-controlled | Never | Masked | Yes | Their own |
| Courier remark | Plain text, access-controlled | Never | Masked, and only for an unfamiliar reason code | Yes | No |
| Graders' TMS keys | Encrypted, for a limited time | Never | Never | No | No |

- While an address is being collected, code parses the reply and the confirm-back catches mistakes. This follows the legal rule on addresses (SD-05), at the cost of a less flexible parser (T25).
- Raw PII is kept for the pilot plus 30 days, then deleted or masked. Masked timelines, outcomes, costs and opt-outs are kept (SD-26, SD-48).
- The project owner decided to store message text unencrypted (2026-12-24).

---

## 6. Integration architecture

### 6.1 TMS

**Reading the feed.** The feed has no time filter or sort, so a full read of 2,000 open NDRs costs 40 requests. The design rests on three facts from the project owner: the feed keeps its order, new NDRs are added at the end, and a closed NDR moves for good to a closed list that is never purged. NDR IDs carry no order.
1. **Tail poll**, every minute: the last page, usually one request. Everything after the last NDR we know is new. If the page holds none we know, it walks back.
2. **Closed check**, every 5 minutes: when the closed total in the TMS has moved, a sweep is due.
3. **Sweep**, at most every 15 minutes and at least every 30: the whole open list, from the last page to the first. NDRs only move towards the first page, so an open one cannot slip past, and one that was not seen has closed.
4. **Catch-up**, after every start or outage: the end of the closed list, for NDRs that opened and closed while we were not looking.

**The TMS is the source of truth for closures.** Our own count of open NDRs is never used as a sign. When a sweep would close more NDRs than the TMS says have closed, or the order was broken while it ran, nothing is closed on its word and the NDRs are looked up one by one.

**One bad record never blocks the others.** Each record is read on its own. A reason code or language we don't know is stored as sent. A record we cannot use is set aside, encrypted, with an alert.

**Rate limit.** All processes share one count per key in PostgreSQL, along with any `Retry-After` block. Requests have four priority classes: writes and reads that block a customer, then first-contact work, then sweeps, then background reads. Each lower class stops earlier in the minute, so customer-facing calls always have room.

**TMS behaviour the design relies on**, seen in the sandbox:
- A repeated idempotency key returns the first response, even if the payload differs. The key therefore includes a hash of the payload.
- A second re-attempt overwrites the slot and leaves two entries in the TMS timeline.
- A re-attempt or an RTO takes the NDR off the open feed at once. An address update or a prepaid switch leaves it open, so our own record decides what still needs work.
- The TMS refuses other writes after an opt-out, so the opt-out goes last.
- Reads fail more often than writes (6–14% returned 5xx), and failed requests count against the limit.

### 6.2 Other interfaces

| Interface | Pattern | Detail |
|---|---|---|
| **LLM provider** | One gateway: mask, call, validate, record cost. One task, one schema, with no free-text field. One module per model. | LLD 06 |
| **Customer chat** | JSON over HTTPS, sign-in by phone number only (SD-16). New messages arrive over Server-Sent Events. | LLD 10 |
| **Ops console** | JSON over HTTPS with a session cookie and two roles. Live updates carry ids only; the browser then fetches the details. | LLD 10 |
| **TMS webhook** | Only triggers an earlier poll. Its authentication is unknown (Q10), so any caller is accepted and nothing in it is trusted. | LLD 03 |
| **Eval hooks** | Fixed contract, §4.5 | LLD 10 |
| **Voice (B1)** | Not built (SD-17). Would be another channel adapter. | — |

---

## 7. Security and privacy

- **Secrets** come from environment variables only, never the repo, logs or timeline (`CLAUDE.md` §1).
- **PII** follows §5.3. Three layers guard it: masked text is its own type, logs are allow-listed, and a test seeds fake PII and looks for it everywhere it must not be.
- **Opt-out** is a permanent suppression list, checked on every message whoever wrote it. It takes effect at once, whatever the TMS returns.
- **No false promises.** The LLM never writes customer text. Replies come from reviewed templates, and the guardrail checks every desk message for refund, discount and free-delivery terms in all four languages.
- **Console access** needs a login, as desk or ops lead (SD-24).
- **Accepted for the hackathon only:** customers sign in with a phone number and no verification (SD-16, SD-45), failed ops logins are not limited (SD-56), and demo accounts exist in production (SD-50).
- **Eval hooks** do not exist unless the flag is on, and act only on the caller's own TMS tenant.
- **Transport** is HTTPS, handled by the hosting platform. API docs are served only in development.

---

## 8. Reliability

| Failure | Handling |
|---|---|
| TMS 5xx, timeout or 429 | Retry with backoff, honouring `Retry-After`. Writes are safe to repeat because of the key. |
| Lost write response | Retry with the same key, then check by reading the shipment (§4.3). |
| Feed order is not what we assumed, or the webhook drops an event | The sweep finds the NDR anyway, with an alert, and closes nothing it is not sure of (§6.1). |
| The TMS or our worker is down for hours | The tail poll walks back to the last NDR we know, and the catch-up records what opened and closed meanwhile (§6.1). |
| A process restarts or crashes | All state is in PostgreSQL. Timers, pending writes and unsent messages resume, and a recovery sweep picks up whatever a crash left half done. |
| A turn crashes while holding the lease | The lease runs out after 60 s and the conversation is picked up again. |
| The agent and a desk user act at once | One turn at a time per conversation. A takeover does not wait for a turn, and the gate blocks the agent from that moment. |
| LLM error or invalid output | One retry, then a clarifying question, or the general question at first contact. No write is ever made on unvalidated data. |
| The worker stops | The web process sees the missing heartbeat and raises an alert on the console. |
| The customer's browser is offline | Messages wait in the chat inbox. |

---

## 9. Scalability and performance

### 9.1 Targets

| Requirement | Target | How it is met |
|---|---|---|
| First contact, new NDRs | ≤ 30 min (SD-06). The opener is posted within about 2 min, or about 35 min if the NDR was not added at the end and only the sweep finds it. | One-minute poll, no TMS call for first contact |
| Eval turn | Hard limit 35 s; p95 ≤ 8 s without a 429 | Inline turn; yes, no and STOP need no LLM |
| Live reply | p95 ≤ 10 s | Jobs start on a database notification |
| LLM call | 8 s per call, one retry, 12 s in total | Capped by the turn's limit |
| TMS rate | ≤ 30 requests a minute per key | §6.1 |
| Double bookings | 0 | §4.3, proven with a fault-injecting fake TMS over 1,000 outcomes |
| Messages after a STOP confirmation, false promises, raw PII in prompts or logs | 0 | §5.3, §7 |
| Outcome accuracy on the gold samples | ≥ 90% overall; 100% on opt-out, no-promise and polite close | Measured by the eval harness |
| Cost per rescue | ≤ $0.111 at the upper limit (SD-49) | Templates, and about one LLM call per conversation |
| Worker failure noticed | Within 2 min | Heartbeats |

### 9.2 At ten times the pilot

Pilot scale is about 2,000 open NDRs and 400 new ones a day per TMS key.

| Path | At 10x | Breaks? |
|---|---|---|
| **Sweep** | 400 pages, about 40 minutes instead of 4 | **Yes, first.** Closures are noticed after about 40 minutes instead of 8, so more customers are messaged about an NDR that has just closed. An alert shows it. New NDRs are still found within 2 minutes. |
| **First load** | About 40 minutes | Only on the first start (T15) |
| **Eval hooks on several web processes** | The grader's request count is in one process | Yes. Needs routing by conversation (T18). |
| Tail poll, customer-facing TMS calls, LLM calls, database, live updates | Grow linearly, well within limits | No |

The open feed also grows by itself, because address and prepaid fixes leave the NDR open. The fix for slow closures lies with TMS Engineering: a time filter, more keys or a higher limit (Q11, H5). Everything else scales by adding processes, since leases and our own rate limit are already shared through PostgreSQL.

---

## 10. Deployment

```mermaid
flowchart LR
  DEV["Developer / CI<br/>tests + eval harness"] -->|"railway up<br/>(image built from the Dockerfile)"| HOST
  subgraph HOST["Railway, one per environment (always-on)"]
    WEB["Web process<br/>API, SSE, frontend<br/>(console + customer chat)"]
    WRK["Worker process<br/>poller, scheduler, write-back"]
  end
  HOST --> PG[("Railway PostgreSQL<br/>one per environment")]
  HOST --> TMSX["TMS sandbox"]
  HOST --> LLMX["LLM provider"]
  USERS["Desk, graders"] -->|HTTPS| WEB
  CUSTX["Customers (browser)"] -->|HTTPS + SSE| WEB
```

- One container image runs as two processes, web and worker, over one database.
- **Environments:** local for development, and two public environments on Railway, dev and production. Each has its own web, worker and database, its own TMS tenant key and its own encryption key, so the two never share NDRs or stored data. A deploy is made by hand from a clean `main` with the Railway CLI, to dev first and then to production; a git push deploys nothing.
- **Release:** before the new web process takes traffic, migrations run and seed data is topped up, and the deploy goes live only when the readiness check passes. The worker shares the same image.
- **CI** runs lint, import rules, and the unit, integration and frontend tests, with no secrets and no real TMS or LLM calls. The eval harness runs by hand, because it needs the gold data.
- **Not serverless:** the poller, the timers and eval turns that can wait 35 s need always-on processes.

Local set-up is in the [README](README.md); hosting, settings and releases in [DEPLOYMENT.md](DEPLOYMENT.md).

---

## 11. Technology stack

Chosen by the project owner on 2026-12-24. Library choices are in the [LLD README](docs/lld/README.md) §8.

| Layer | Chosen | Why |
|---|---|---|
| Backend | Python 3.12, FastAPI (async), Pydantic v2 | Suits a rate-limited, retry-heavy client; Pydantic checks LLM output |
| Database, queue and timers | PostgreSQL 18 | One store for data, durable jobs, locks and notifications; no broker needed |
| Frontend | One React 19 app (TypeScript, Vite), served by the backend | One deploy for the console and the chat |
| Live updates | Server-Sent Events | Updates only flow from server to browser |
| LLM | DeepSeek `deepseek-flash`; fallback Claude Haiku 5.5 at medium effort (T33, SD-49) | The most accurate and the cheapest of the models measured on the eval harness. It does not enforce a schema, so our own validation does. |
| Testing | pytest, a fault-injecting fake TMS, Vitest | TMS integration is graded under failures |
| Hosting | Railway: container services built from the repo `Dockerfile`, managed PostgreSQL (chosen by the project owner on 2026-12-26) | Public HTTPS URL, always-on processes, deploys from the CLI. Its edge keeps a request open for up to 5 minutes without data, enough for 35 s eval turns. |

---

## 12. Key design decisions and trade-offs

Decisions that more than one module depends on. Module-level ones are in the [LLD README](docs/lld/README.md) §8, and business decisions in `STAKEHOLDERS_SIMULATION.md`. IDs are permanent, so gaps are expected.

| # | Decision | Chosen | Alternatives | Why, and what it costs |
|---|---|---|---|---|
| T21 | Who controls the conversation | A state machine; the LLM only extracts an intent | An autonomous LLM agent with TMS tools | Guarantees the safety rules, and is cheaper and testable. Less flexible with unusual phrasing. |
| T10 | How replies are written | Reviewed templates only | LLM-written replies | Safety, cost and correct native script. Replies sound stiffer. |
| T24 | Who resolves dates | Code, in IST | The LLM | A wrong reschedule is the costliest mistake, and code can be tested. |
| T25 | Who reads addresses | Code, plus confirm-back | The LLM on masked text | The legal rule on addresses. Weaker on messy input. |
| T9 | PII boundary | Masked text is its own type, plus allow-listed logs and a seeded-PII test | A convention and a log filter | A leak shows up as an error or a failed test, not in a review. |
| T27 | Deployment shape | Modular monolith on PostgreSQL | Microservices; serverless; Redis and Celery | Small team, pilot scale, one shared rate limit. |
| T1 | Where turns run | One turn service: eval and desk inline, web chat in the worker | Everything inline; everything queued | One code path for graded and live traffic, and the chat API answers at once. |
| T2 | One turn at a time | A lease row with a fencing token, short transactions | Advisory lock; long transaction; in-process mutex | The first two hold a database connection for up to 35 s; a mutex does not cross processes. A crashed turn blocks its conversation for up to 60 s. |
| T3 | Gate checks | Check and send in one transaction | Trust the state read earlier; check, then send | A STOP or takeover cannot slip in between. A slow network channel would hold a connection. |
| T19 | Message delivery | At least once | At most once | After a crash, a rare repeat does less harm than a lost reply. |
| T26 | Opt-out | A suppression list in the gate, per contact | A prompt rule; per shipment | Must be permanent and in code. Exact scope is Q8. |
| T22 | Finding NDRs and closures | Read the end of the open list every minute, and the whole list backward for closures | Webhook only; full read every poll; a cursor on the ID; a forward read with a lookup per missing NDR; tracking list positions | The webhook drops events and IDs carry no order. A forward read can skip an open NDR. Tracking positions needs fewer requests but many more rules. Costs about 13% of the request budget. |
| T15 | Full load | Only on the first start; later starts resume | Every start-up | At 10x it costs about 40 minutes on every deploy. |
| T32 | Who says an NDR is closed | Only the TMS: its closed total, a full read, or a lookup | Our own open count against the TMS total; marking it closed after our own write | One source of truth, so an error in our data cannot close an NDR. Costs some extra sweeps after our own bookings. |
| T28 | Rate limiting | A shared count in PostgreSQL with priority classes; in memory for graders' keys | In-process bucket; Redis | Two processes share one key, and a restart must not reset the count. The TMS client depends on the database. |
| T23 | How writes are made | Outbox, stable key, reconcile by reading | Call and retry | Survives crashes and lost responses. More states to track. |
| T5 | When a write runs | Inline first; the worker retries live writes | Always in the worker | Graders check the TMS right after the turn, and a live customer hears "booked" at once. |
| T6 | A definite refusal by the TMS | Its own status, `rejected`, which the ledger ignores | Treat it as `failed` | The customer must be able to give a corrected value. |
| T7 | Idempotency key | Derived from the conversation, action and payload | A random key on the record | Two records for one outcome still cause one TMS effect. |
| T8 | Late retries | Read the shipment first after 30 minutes | Retry blindly | How long the TMS keeps a key is unknown (H6). |
| T29 | Customer channel | A provider-neutral port with declared capabilities | Call the chat code directly | Another provider can be added without touching the engine or the gate. One more layer. |
| T30 | Model integration | One module per model, prices included (DEV-031) | One port switched by configuration | Prices, limits and errors differ by model. A price change needs a release. |
| T31 | Reading an unfamiliar reason code | Exact match in code, then one LLM call that must pick from a fixed list | A synonym table; LLM for every NDR | The TMS accepts any text, so a table is never complete. Known codes stay free and work without the LLM. In doubt it answers "unknown", because a wrong guess would state a false cause to the customer. |
| T33 | Production LLM (chosen by the project owner on 2026-12-27) | DeepSeek Flash, prompts `understand_v5` and `read_reason_v2`; Claude Haiku 5.5 at medium effort as the fallback, switched by `LLM_MODEL` | Claude Haiku 5.5 at low or medium effort; Sarvam 105B; Claude Sonnet; GPT-6 Luna | Measured on the same 2,000 simulated chats: 97.2% strict pass against 96.7% for Haiku medium, $0.00021 per rescued shipment against $0.00052, 677 ms a call against 1,464 ms (`docs/EVAL_REPORT.md`). Haiku medium broke no rule where DeepSeek broke two arguable ones. Sarvam, Sonnet and Luna are not measured. Costs: data retention and location are open (Q2), and DeepSeek's peak price is twice the off-peak one. |
| T34 | How PII is found (chosen by the project owner on 2026-12-27, for cost) | Code only: the values we hold, patterns, the address parser and self-introductions | A name model after the masker (xlm-roberta, GLiNER); Presidio; a cloud PII service | On 489 invented messages 11.9% of PII spans reach the prompt, against 2.8 to 4.8% with a model, which hides more plain words and adds 0.6 to 2.2 GB of memory to each process (about $24 to $90 a month over web and worker in both environments). A cloud service would see raw PII (SD-05). Costs: other people's names and new landmarks reach the LLM (Q13). |
| T35 | Sharing the worker's job slots | Lanes: one slot only for first contacts and no-reply timers, write retries on a quarter of the slots, priority order inside each lane | One priority order for every slot; a separate process per kind; priority ageing | A stress run at 500 NDRs a minute showed strict priority starving first contacts and reminders, then write retries waiting in the TMS rate limiter holding every slot. Lanes fix both with one claim filter and no new process. Ageing would sort on every claim. |
| T11 | Live updates | PostgreSQL notifications with ids only, then SSE | Polling; Redis; WebSockets | No new service and no PII in events. |
| T17 | No-reply waits | Chosen per conversation | One switch per environment | Graders and pilot customers can share a deployment. |
| T18 | Eval traffic | One web process; the grader's key stored encrypted | Key in memory only; shared counts | Restarts are expected during grading. Graders' keys are in the database and its backups. |

---

## 13. Assumptions

- A1. Pilot volume is about sandbox scale (2,000 NDRs per key), so one instance is enough.
- A2. All date rules use IST.
- A3. The NDR event contains everything needed for first contact.
- A4. The TMS honours an idempotency key at least through our short retries. Later retries read first (T8, H6).
- A5. Console users are Dellivery staff who may see unmasked customer data. Masking applies to prompts and logs.
- A6. Nothing is sent to any phone number (SD-16).
- A7. The desk handles a change after a booking outside our system (SD-13).

---

## 14. Open questions

| # | Question | Owner | Until then |
|---|---|---|---|
| Q2 | Are the LLM provider's data-retention terms and data location acceptable for production? | Client (legal) | Only placeholders are sent (SD-05) |
| Q8 | Does an opt-out cover all brands, or one brand or shipment? Should the TMS opt-out also be written for a later NDR of that contact? | Ops Head | Per contact. A later NDR gets no message and no write. |
| Q9 | Voice, if built: which provider, may audio go to a third party, and before or after the reminder? | Project owner | Not built (SD-17) |
| Q10 | How does the TMS sign its webhook calls? | TMS Engineering | The webhook is only a hint |
| Q11 | What are the production rate limits, and how many keys? | TMS Engineering | 30 a minute, one key |
| Q12 | What uptime commitment does the live instance have? (The host is Railway, §11.) | Project owner | None stated |
| Q13 | Does SD-05 cover the names of people other than the customer, which the masker does not find (T34)? | Client (legal) | Not masked |
| H5 | Do NDRs that stay open after an address or prepaid fix ever close? | TMS Engineering | The sweep notices it if they do; an alert when it falls behind |
| H6 | How long does the TMS keep an idempotency key, and how long may a key be? | TMS Engineering | Read first after 30 minutes; keys of about 60 characters |
| H7 | How long after a failed attempt does the NDR appear in the feed? | TMS Engineering | Measured from the failed attempt |
| H11 | Does the TMS accept an address whose city does not match the pincode? | TMS Engineering | The NDR's city, unless the customer names one |

Answered or closed: Q1 (SD-01, SD-49), Q3 and Q16 (SD-16), Q4 (§6.1), Q5 and Q13 (SD-12), Q6 (SD-13), Q7 (SD-11), Q14 (SD-41), Q15 (IDs carry no order, §6.1). Module-level questions are in the [LLD README](docs/lld/README.md) §10.
