# Architecture: Dellivery NDR Rescue Agent

**Status:** Reviewed and approved by the project owner (2026-12-25). Reconciled with the code on 2026-12-25: the code (`app/`, `frontend/`, `eval_harness/`, `tests/`) is the source of truth, and this document describes the system as built. History: approved on 2026-12-24, revised the same day after review concerns on polling (§6) and rate limiting (§3, §8, §12) and after the high-level design (refinements R1–R8 applied). The customer channel moved from a Telegram bot to the WhatsApp Cloud API and then, by the project owner's decision, to a WhatsApp-style web chat in the same frontend as the ops console, with sign-in by phone number only (SD-16). The project owner chose the stack in §11, asked for the customer channel to stay swappable (§3, Channel adapters), decided that message text is stored unencrypted, and chose one integrated model with USD costs (SD-49).
**Source of requirements:** [`PROJECT_REQUIREMENTS.md`](PROJECT_REQUIREMENTS.md) (requirement IDs M1–M6, G1–G2, B1–B3) and [`docs/discovery.md`](docs/discovery.md).
**Scope of this document:** system structure, components, data flows and key decisions. API contracts, state machines and budgets are in the HLD ([`docs/hld/HLD.md`](docs/hld/HLD.md)). Code-level design (schemas, signatures, algorithms, tests) is in the LLD ([`docs/lld/`](docs/lld/README.md)).
**Business decisions:** recorded in [`STAKEHOLDERS_SIMULATION.md`](STAKEHOLDERS_SIMULATION.md) and cited here as SD-xx. All of them are decided. The differences found between the earlier documents and the code are in [`docs/deviations.md`](docs/deviations.md), all approved and folded into these documents.

---

## 1. System overview and approach

The system watches the Dellivery TMS for failed delivery attempts (NDRs). It contacts each customer on a chat channel in their language, works out a fix (new slot, corrected address, prepaid switch, or a confirmed RTO), writes the outcome back to the TMS, and gives the NDR desk a live console with human takeover and metrics.

**Approach: a modular monolith built around a deterministic conversation engine, with the LLM used only to understand messages.**

| Principle | What it means here | Why |
|---|---|---|
| **Code decides, the LLM interprets** | A state machine per reason code owns the flow: what to ask, when to confirm, when to write, when to stop. The LLM only turns a customer message into a structured intent and slots. | Confirm-before-write, one reminder, no double booking, STOP and no-promise rules must hold every time, not most of the time. The rules can then be tested. Fewer LLM calls also keeps cost under $0.111 per rescue. |
| **Rules enforced in code, not only in prompts** | Date windows, pincode validation, opt-out, no-discount and PII masking are code paths that the LLM cannot get around. | Required by §4 of the requirements ("enforced in code", "output guardrails as well as prompt rules"). |
| **The TMS is unreliable, so writes are made durable** | Every write is recorded first (outbox), sent with a stable idempotency key, retried, and checked against shipment state when the result is unclear. | Random 5xx errors, 429s and lost responses to writes that succeeded. Couriers are penalised for double re-attempts. |
| **Polling is the source of truth** | The NDR feed is polled. The webhook only triggers an earlier poll. | The webhook drops events. |
| **One deployable, one database** | One service (web API plus background worker) and PostgreSQL. No message broker or microservices. | Pilot scale and a small team. The real throughput limit is the TMS rate limit (30 req/min/key), not our compute. |

---

## 2. Architecture diagram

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

---

## 3. Components

| Component | Responsibility | Talks to |
|---|---|---|
| **TMS client** | The only path to the TMS. A rate limiter per API key (30 req/min) with priority classes (customer-facing writes first, then first-contact work, then polling, then reconciliation reads). For our own TMS key the limiter's state is **kept in PostgreSQL**, not in process memory, because the web and worker processes share that key and a restart must not reset the count: each request first claims a slot in the key's current one-minute window, and lower classes may only use the window up to their own cap. A 429 from any process records `Retry-After` as a shared "blocked until" time, and every process waits for it. Part of each key's budget is kept free for customer-facing writes, including eval-hook writes (§4.5), so they don't wait behind polling. Classes, highest first, each with a ceiling on the total used in the minute beyond which it waits: **P0** writes and reads that block a customer reply (27), **P1** first-contact work, meaning the cursor poll and the eval-start lookup (20), **P2** the rolling and forced full sweeps (12), **P3** background reconciliation reads (8). P0 always keeps at least 7 requests a minute (HLD §4.11). Exponential backoff with jitter on 5xx, for reads as well as writes. Reads fail more often than writes, and 5xx responses count against the limit, so the budget allows 10–15% extra for read retries. Walks pagination. Attaches `Idempotency-Key` on writes. Keeps keys out of logs. | TMS |
| **Ingestion** | Polls open NDRs on a schedule, deduplicates by `ndr_id`, stores new events and works out each one's first-contact deadline (`attempted_at` + 30 min). Polling is incremental (§6), but the `ndr_id` cursor only saves requests: a background sweep and a count check (§6) catch anything the cursor misses. A webhook event only triggers an earlier poll. Only one poller runs at a time, enforced by a PostgreSQL advisory lock, so an overlapping deploy cannot double the polling. A full sweep runs only on first boot, or when a check forces one. A restart carries on from the stored cursor. An NDR counts as new when it is first seen after that first-boot sweep finished (SD-06). Notices when an NDR closes in the TMS and ends its conversation. An NDR can stay open in the TMS after our write (address update, prepaid switch), so our own record of "handled" decides whether it needs work, not the TMS's open status (SD-10). Every conversation we close marks its NDR as handled by us; the TMS status is never changed by us (SD-55). Each NDR is a separate case. A new failure on a shipment arrives as a new NDR and is not linked to earlier ones (SD-07). | TMS client, DB, Scheduler |
| **Scheduler** | Durable timers stored in the DB as jobs, claimed with `FOR UPDATE SKIP LOCKED`. Each job checks a guard when it fires (for example "no reply since the opener") and does nothing if the guard fails, so a reply never has to cancel a job. The timers are: a first-contact queue ordered by time left to the deadline, the single reminder 12 hours after the opening message if there is no reply, escalation to the ops queue 12 hours after the reminder, and retries of pending writes. The waits are configurable (`NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY`, `EVAL_NO_REPLY_DELAY` in `.env.example`). The eval setup uses 5 minutes for both waits (SD-12). The scheduler also queues each conversation's STOP write plan and the sends a channel could not take, and a maintenance sweep every 10 minutes recovers writes and messages a crash left unsent. The wait is chosen per conversation: conversations started through the eval hooks use the eval wait, so graders and pilot customers can share one deployment. | DB, Orchestrator |
| **Conversation orchestrator** | Runs one conversation at a time per shipment (serialised per conversation). The lock is a lease row on the conversation with a fencing token checked on every commit, held only in short transactions, so a long turn does not hold a database connection. Picks the flow from the reason code and brand config. Moves the state machine (collect, then validate, then confirm back, then write, then close). Handles interrupts in any state: STOP, abuse, refusal, discount or refund request, off-topic. Hands control to a human on takeover. Fallbacks (SD-22): when the customer declines the main fix, it offers the other allowed fixes with cancellation last; after 3 failed tries on the same question it hands over to ops; after a late reply to a handed-over conversation it picks up again, unless a desk user has taken over. | Understanding, Domain rules, Write-back, Reply composer, DB |
| **Understanding (NLU)** | Detects language and script (Unicode script first, the LLM for English vs Hinglish). Replaces PII with placeholders (§5.3). Calls the LLM for a structured intent and slots, validated against a schema. Catches STOP, clear abuse and "don't message me, call me" in code before any LLM call. STOP is the exact word, or a message made only of reviewed opt-out phrases and politeness, in every flow (DEV-005). Abuse uses a keyword list per language. "Call me instead" goes to the desk and is never an opt-out (SD-34). The LLM is the backup for anything the lists miss. Skips the LLM entirely for address text (§5.3). | LLM, Cost meter |
| **Domain rules** | Turns relative dates ("parso", "day after tomorrow", weekday names) into IST dates. Enforces today to +3 days, no Sundays, three slots. Checks the pincode format in code (6 digits) first, then serviceability through the TMS (B2, results cached per pincode). Parses address replies. Applies per-brand allowed actions, tone, languages and ops contact (G2). The brand's languages set the opener language only. Replies always follow the customer's language (SD-25). | TMS client |
| **Write-back** | Turns a confirmed outcome into a TMS write. Records it in the outbox before sending, derives a stable idempotency key from the conversation, action and payload, retries with the same key, and reads shipment state to reconcile if retries run out. It tries the write inline in the turn first; the outbox is the durable record, and the worker retries live writes left pending. A 409 or 422 marks the write *rejected*, a definite "not applied", so the conversation can ask again and send a corrected write. Before any retry more than 30 minutes after the first attempt, it reads shipment state first, because how long the TMS keeps a key is unknown (A4). Records every step on the timeline. At most one active or successful write per action type per NDR, so a booked slot is never changed, by the agent or a desk user (SD-13, SD-24). Rejected writes don't count. STOP writes the opt-out only and never an RTO (SD-41). Once an RTO is confirmed, the ledger refuses every further write on that shipment, from the agent or a human (SD-19), because the TMS would accept a re-attempt and undo the RTO. The only exception is the opt-out write (SD-20). A desk user can't send a shipment back while a re-attempt for it is still pending; once the re-attempt is booked, a desk RTO is allowed (SD-53). | TMS client, DB |
| **Reply composer** | Builds every outbound text from per-language templates (English, Hinglish, Hindi in Devanagari, Tamil in Tamil script; native script is B3, in scope per SD-17), with the brand's tone setting the greeting. The LLM never writes customer text, so the values filled into a template are always our own. Runs the output guardrail (no refunds, discounts or free-delivery promises; no leaked placeholders) and falls back to a safe template when it trips. The guardrail also checks desk messages (SD-24). Reviewed templates skip the word-list check, because a template that declines a discount would trip it. The template wording is written during the build; no outside approval is needed (SD-29). | Outbound gate |
| **Outbound gate** | The last check before anything reaches a customer. Blocks every message to opted-out customers, stops agent messages while a human has taken over, and enforces "one reminder only". It reads the opt-out and takeover state fresh from the database on every send, not from the state loaded at the start of the turn, so a STOP or a takeover that lands mid-turn takes effect at once. Rules that depend on the channel (a session window, templates, whether the business may start a conversation) come from the channel's declared capabilities. The web chat has none of these limits. | Channel adapters |
| **Channel adapters** | One provider-neutral interface over the customer channels, so the provider can be swapped. Each provider declares its capabilities: whether the business may start a conversation, whether a session window limits free text, and whether it sends pre-approved templates. The outbound gate enforces the rules from those declarations, so no module outside the provider knows which platform is in use. The pilot channel is a **WhatsApp-style web chat** in our own frontend (SD-16). The agent posts messages into the customer's chat inbox, and the customer's browser receives them live over Server-Sent Events. A customer signs in by typing their phone number, with no password or verification, accepted by the project owner for the hackathon only. Delivery is "delivered" when the customer's chat screen fetches the message and "read" when the thread is on screen. An *eval* adapter collects replies for the synchronous eval response. WhatsApp, Telegram or voice (B1) could be added later behind the same interface ([`docs/lld/09-customer-channels.md`](docs/lld/09-customer-channels.md) §3.6). | Customer |
| **HTTP API + realtime** | Endpoints for the ops console (list, filters, conversation view, takeover, metrics), the customer web chat (sign-in by phone number, chat list, thread, send, read receipts), the TMS webhook receiver and the eval hooks (only when the env flag is on). Pushes live updates to the console and to the customer's chat over Server-Sent Events. Serves the one React frontend that holds both. The worker's changes reach the web process through PostgreSQL `LISTEN/NOTIFY`, which carries ids only, never PII. | All of the above |
| **Ops console** | Browser app for the desk and the Ops Head: live conversation list with filters, conversation and timeline view, takeover and hand-back, metrics (contacted, resolved, rescued %, time to first contact, time to resolve, cost metrics from §2.1 of the requirements). | HTTP API |
| **Cost meter** | Records the cost of every answered LLM call against its conversation, as a lower and upper limit in US dollars from the model's own pricing module (SD-49). Web chat messages cost nothing. Feeds console metrics and the eval harness. | DB |
| **Eval harness (G1)** | Offline runner (`eval_harness/`, `scripts/eval-harness.sh`) that replays the gold sample conversations through the eval HTTP API of the real application and its job runner, against the fake TMS, in a database it creates and drops. It scores what reached the customer and the TMS against the gold labels and reports accuracy and cost metrics, with a keyword stand-in for the model or, billed and capped, the real one. Not part of the live request path. | HTTP API |

---

## 4. Key workflows

### 4.1 NDR ingestion to first contact

1. The poller reads open NDRs incrementally (§6): a full sweep on first boot, then only the pages after the highest `ndr_id` seen, with a background sweep and a count check as safety nets. A webhook `ndr.created` only triggers an earlier poll.
2. New `ndr_id`s are stored with a first-contact deadline. Duplicates are ignored.
3. The scheduler picks NDRs in order of time left to the deadline. The 30-minute target applies only to new NDRs, those that arrive after start-up (SD-06). They come first. The older backlog is worked through after them in deadline order.
4. The orchestrator opens a conversation. The opening language comes from `preferred_language`. The language is never guessed from the pincode (SD-14). When `preferred_language` is null (about 31% of events), the opener is in English, and the conversation switches to whatever the customer replies in (SD-15).
5. The opener for the reason code is posted through the outbound gate into the customer's web chat inbox, in the opening language and its own script (SD-30). First contact needs **no TMS request**, because the NDR event already holds what we need. First contact counts when the opener is *delivered*, which on the web chat means the customer's chat screen has received it (SD-23). Time to first contact therefore depends on how fast polling picks up new NDRs **and** on when the customer opens the chat, which nothing in the web chat prompts them to do (SD-16).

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
  N->>N: detect language, mask PII, check STOP/abuse in code
  N->>L: text with placeholders + state
  L-->>N: intent=reschedule, when=+2 days, slot=morning
  N->>O: validated intent + slots
  O->>R: resolve date in IST, check window and Sundays
  R-->>O: concrete date, slot
  O->>C: confirm back (template, customer's language)
  C->>O: "Haan sahi hai"
  O->>W: confirmed outcome
  W->>W: outbox entry + stable idempotency key
  W->>T: POST reattempt (Idempotency-Key)
  T-->>W: 200
  W->>O: written
  O->>C: closing message
```

Every step (message in and out, LLM call metadata, validation result, write attempt, write result) goes on the per-shipment timeline.

### 4.3 Lost response on a write

1. The write is sent and the connection times out or returns 5xx. The TMS may still have applied it.
2. Write-back retries with the **same** idempotency key, with backoff and `Retry-After` respected. The TMS replays the stored response for a repeated key (header `idempotent-replay: true`), so a retry gives a definite answer.
3. A 409 or 422 is a definite "not applied": the write is marked *rejected* and the customer is asked again. If the result is still unclear after the retry limit, it reads shipment state. If the change is there, the write is marked *reconciled*. If not, it is retried later by the scheduler (live conversations only; eval turns have a time limit, §4.5). If it keeps failing, it goes to the ops queue.
4. A retry that comes more than 30 minutes after the first attempt reads shipment state first, in case the TMS has already forgotten the key (A4).
5. The same logical action never gets a new key. The key includes a hash of the payload: the TMS answers a reused key with the original result even when the payload differs, so a key without the payload could confirm a change that was never made. Our own ledger also refuses a second write of the same action type for the same NDR, so a booked slot is never changed (SD-13).

### 4.4 Other flows

| Flow | Behaviour |
|---|---|
| **Address issue** | Collect line1, landmark and pincode. Check the pincode format in code, then serviceability (B2). On failure, ask again (11 gold cases start with a bad pincode). Confirm the full address back, then write the address. No follow-up re-attempt write: the TMS handles the next attempt (SD-11). |
| **COD not ready** | Offer the prepaid switch only. Write the payment-mode change, and the TMS sends the payment link. No discounts. The conversation ends there: the TMS handles the status from then on, and no re-attempt is written (SD-10). |
| **Refused: "not ordered"** | Do not argue. Confirm the cancellation with the customer, then write RTO (SD-04). |
| **Refused: "refused at door"** | Ask why and give options that fit the answer (for example a new slot, an address fix or a prepaid switch). The last option is "Should we cancel the order?". Write RTO only after the customer confirms (SD-04). |
| **Heading towards RTO (any reason)** | Before closing in a way that leads to RTO, ask the customer whether they want to cancel. Never go straight to RTO (SD-04). |
| **Declined fix, failed tries, late reply** | Offer the other allowed fixes, with cancellation last. After 3 failed tries on the same question, hand over to ops. After a late reply to a handed-over conversation, pick up again unless a desk user has taken over (SD-22). |
| **STOP** | Caught in code before the LLM. The suppression list takes effect at once, whatever the TMS returns. One confirmation goes out, then the outbound gate blocks everything that follows. The TMS opt-out write goes through the write queue and is retried there. Nothing else is written: a booking or fix already made stays, and STOP never returns the order (SD-41). |
| **Abuse** | Close politely and offer the ops contact. No write-back. Flagged in the console. |
| **Off-topic / discount or refund ask** | Steer back to the delivery, or decline and offer a re-attempt or a return. The output guardrail backs this up. |
| **Slot change after booking** | Not allowed (SD-13), through the agent or the console (SD-24). The agent says the booking stands, and any further request goes to ops, who handle it outside our system (assumption A7). |
| **After a booked re-attempt** | The agent still makes a prepaid switch, confirmed back first; the outcome stays `rescued_reattempt`. An address change and every other request get "the booking stands" and go to ops (SD-54). |
| **No reply** | 12 hours after the opening message, the scheduler posts exactly one reminder to the customer's chat. It waits another 12 hours (configurable; 5 minutes for each wait in the eval setup), then escalates to the ops queue (SD-12). Voice (B1) is future scope (SD-17). |
| **After RTO** | The conversation ends. Nothing more is written to the shipment, whoever asks (SD-19). The opt-out write is the only exception (SD-20). When an RTO from the TMS side overrides a re-attempt the customer asked for, the customer gets one message: the order is being returned, with the brand's ops contact (SD-53). |
| **New failure on the same shipment** | Arrives as a new NDR and starts a new conversation. It is not linked to the earlier NDR (SD-07). |
| **Human takeover** | A desk user takes a conversation. The agent stops sending, and the user's messages go through the same outbound gate. Any write the human makes goes through the same idempotent write-back path and ledger, and is recorded on the timeline. Desk messages pass the same guardrail (SD-24). The desk's messages appear in the customer's chat at once. The user can hand back to the agent. An ops lead can also release another user's takeover (SD-24). |
| **NDR closed in the TMS mid-conversation** | Ingestion sees the status change. The orchestrator ends the conversation and no write is made. |

### 4.5 Eval hooks (hackathon, behind an env flag)

- **Start conversation:** load the NDR for the given AWB using the caller's TMS key, open a conversation and return the opener messages.
- **Send message:** run the full customer turn from §4.2 **synchronously**, including any TMS write-back and its retries, then return the agent's replies.
- **Time limit on a turn:** each eval turn has a time limit of about 35 seconds, enough for one `Retry-After` wait (up to 33 s seen in the sandbox). Within it, write-back retries with the same key; the replayed response settles the outcome. A reconciliation read happens only if the retries run out. If the write is still unresolved at the limit, the reply says so honestly ("we're confirming your booking"), and the write stays pending for the ops queue. Writes on the caller's key get reserved budget in its rate-limiter bucket, so they rarely wait on a 429.
- **No-reply path:** in the eval setup both waits (before the reminder, and from the reminder to the handover) are 5 minutes instead of 12 hours (SD-12), so the reminder and the handover to ops happen within a test run.
- **Testing the lost-response path:** the sandbox never lost a response in our tests (0 of 40 writes), so this path is proven with our own fault-injecting TMS fake.
- **The caller's TMS key** gets its own rate-limiter bucket. The bucket is held in memory. The key is held in memory and also stored **encrypted** in PostgreSQL (`eval_key`) until 7 days after the last eval call, so a restart does not end the conversation (DEV-032). It is never logged. This is the one in-memory limiter. A restart empties it, and the 429 and `Retry-After` handling absorbs any overshoot. Our own key uses the shared limiter in §3.
- **One web process for eval traffic.** A grader key's request count lives in one process's memory, so the eval hooks need a single web process, or routing that sends every request for a conversation to the same process. Two processes would each count separately and could pass the TMS limit.

---

## 5. Data architecture

### 5.1 Data model (conceptual)

| Entity | Key fields | Relationships |
|---|---|---|
| **NDR event** | tenant ref (a label for the TMS key's tenant, never the key) + ndr_id as the key, awb, brand, reason_code, courier_remark, attempt_no, attempted_at, payment_mode, cod_amount, first-contact deadline, new or backlog (SD-06), TMS status, handled by us (SD-10; set whenever we close its conversation, SD-55) | Belongs to a Shipment and a Customer contact. Has zero or one active Conversation. |
| **Shipment** | awb, last known TMS status | Has many NDR events and Timeline events. |
| **Customer contact** | contact id, phone (stored encrypted, with a hash for lookup), name, preferred / detected language, opted-out flag | Has many NDR events. Opt-out applies to the contact, not only the shipment (Q8). |
| **Conversation** | id, ndr_id, channel (webchat / eval), state, language and script, mode (agent / human), assigned desk user, version, lease owner and expiry, reminder sent, failed-try counts, needs-ops flag and reason, outcome, opened / first-contact / resolved times | Has many Messages, Write actions, Jobs and Cost records. |
| **Message** | conversation, direction, author (customer / agent / human / system), kind (opener / reply / reminder / STOP confirmation / handover / human), text, language, channel message id (unique, for dedupe), delivery (queued / sent / delivered / read / failed / blocked / awaiting pickup), sent time | Belongs to a Conversation. |
| **Write action (outbox)** | conversation, action type, payload, idempotency key, source (agent / human), status (pending / sent / confirmed / reconciled / rejected / failed), reject code, attempt count | Belongs to a Conversation. Has Timeline events. At most one active or successful row per NDR and action type, enforced by a partial unique index. |
| **Timeline event** | awb, type, source (ingestion / agent / human / TMS), time, masked details | Append-only. Belongs to a Shipment. |
| **Cost record** | conversation, component (LLM), units (provider, model, token counts), cost (USD, lower and upper limit), latency | Belongs to a Conversation. |
| **Poll state** | id prefix, cursor (highest `ndr_id` seen and its page), first-boot sweep finished at (the new-versus-backlog line, SD-06), last full sweep time, rolling sweep position, cursor trusted, forced full sweep | One row for our own tenant. Not linked to other entities. |
| **Job** | kind (first contact, inbound turn, send, reminder, handover, write retry, write settled, STOP plan, NDR closed), conversation, due time, priority, status, attempts, lock owner and expiry, dedupe key, last error | Belongs to a Conversation (most kinds). The durable timers of the scheduler. |
| **Process heartbeat** | process (web / worker), last seen | One row per process. Feeds the "worker stopped" alert. |
| **Eval key** | conversation, the grader's TMS key (encrypted), expiry | At most one per eval Conversation. Deleted 7 days after the last eval call. |
| **Rate-limit window** | key label (our own key only, never a customer's), window start, requests used per priority class, blocked-until time | One row per key per minute. Not linked to other entities. |
| **Brand config (G2)** | brand, tone, allowed actions, languages (opener only, SD-25), ops contact (SD-22) | Applies to NDR events of that brand. |
| **Ops user** | username, password hash (argon2id), role (desk / ops lead), sessions | Takes over Conversations. |
| **Customer session** | token hash, tenant ref, phone hash, expiry | Signs a customer in to the web chat (SD-16). |
| **Alert** | kind, raised and cleared times, ids and counts only | Shown on the console. |
| **Pincode cache** | tenant ref + pincode as the key, valid, serviceable, checked at | Answers kept 24 hours (B2), per TMS tenant. |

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

- **The TMS owns** shipment state and NDR facts. We keep a copy for the console and for scheduling, and reconcile against the TMS when unsure.
- **We own** conversations, messages, the outbox, the timeline, cost records, brand config and the suppression list.
- **Metrics** (contacted, resolved, rescued %, re-attempt success, time to first contact, time to resolve, cost per attempt, effective cost per rescue) are computed from our own records. Pilot volume does not need a separate analytics store.
- **"Rescued"** is a successful write-back that avoids RTO: a re-attempt booked, an address updated or a prepaid switch (SD-01, SD-02). The delivery outcome is out of scope. The TMS shows no delivery status after `REATTEMPT_SCHEDULED`, so no metric depends on what happens after our write.
- **Time to first contact** is reported for new NDRs only. The backlog is reported separately (SD-06). First contact is when the opener is delivered: the customer's web chat screen receives it, or the eval hook returns it (SD-23).
- **Resolved** means a final outcome: rescued, RTO, opted out, abuse-closed or closed in the TMS. Hand-overs to ops are reported separately as "escalated". Time to resolve runs from first contact, and "from failed attempt" is reported alongside (SD-23).

### 5.3 PII flow

```mermaid
flowchart LR
  IN["Customer message<br/>(raw)"] --> DBR[("DB: raw text,<br/>access-controlled")]
  IN --> MASK["PII masker<br/>phone, name, pincode, address to placeholders"]
  MASK --> LLM["Hosted LLM"]
  LLM --> OUT["Structured intent<br/>(no free text)"]
  OUT --> HYD["Code decides; reply from a template<br/>filled with our own values"]
  HYD --> CUST["Reply to customer"]
  MASK --> LOGS["Logs + timeline<br/>(masked only)"]
```

- Names, phone numbers, pincodes, address text and other sensitive personal data are replaced with placeholders before any LLM call and before anything is written to logs (SD-05). For example, the prompt reads "the customer's phone number [phone number] and address: [address]", never the real values. A redaction filter on the logger is a second line of defence.
- **Address text never goes to the LLM.** While the conversation is collecting an address, the reply is parsed by code (pincode pattern, landmark markers such as "near", "ke paas", "opp", Tamil equivalents, the rest taken as line1). Confirming back to the customer catches parsing mistakes. This follows the legal rule (no customer addresses to third-party AI), at the cost of a less flexible parser. This rule matched all 55 gold address samples, but those samples are heavily templated and the graders' hidden conversations will be phrased more freely. The parser is therefore tested on paraphrased variants as well (G1).
- Raw PII is kept only in the database (encrypted where it is sensitive) and shown only to authenticated desk users. It is kept for the pilot plus 30 days, then deleted or irreversibly masked. Masked timelines, outcomes and cost records are kept (SD-26).
- **Message text is stored as plain text** (the project owner's decision, 2026-12-24), access-controlled like the rest of the database. Names, phone numbers and addresses stay encrypted. The customer web chat shows a customer's conversations to anyone who types their phone number; this is accepted for the hackathon only (SD-16). No third-party messaging service receives customer data.

---

## 6. Integration architecture

| Integration | Pattern | Notes |
|---|---|---|
| **TMS NDR feed** | Scheduled paginated polling (50 per page). Dedupe by `ndr_id`. **The `ndr_id` cursor is an optimisation, never the only way to find an NDR.** (1) *Cursor poll:* remember the highest `ndr_id` seen, read the pages after it plus one page back. Ids are compared by their numeric suffix, not as plain strings, so a width change such as 99999 to 100000 cannot break the order; an id that does not match the expected pattern forces a full sweep. (2) *Count check:* every page reports the open `total`. If it is higher than the number of open NDRs we know of, some are unseen, and a full sweep starts at once. (3) *Order check:* if any page shows an NDR with an `ndr_id` below the cursor that we have not stored, the ordering assumption is broken: the flag is set, the console shows an alert, and the cursor is no longer trusted until a full sweep finds nothing new on several runs in a row. (4) *Rolling background sweep:* a low-priority class reads a few pages each cycle and cycles through the whole feed, so every open NDR is re-checked about every 15 minutes at pilot scale (40 pages at about 3 requests a minute, about 10% of the budget). The interval is configurable. Also a full sweep on first boot. | The feed has no time filter or sort; only `status` and `awb` work (Q4). In the sandbox `ndr_id` was ascending and one NDR we created appeared at the end. That is a single observation, and whether production keeps that order is unknown (Q15), so the design does not depend on it. A missed NDR is found within one rolling-sweep cycle (about 15 minutes), which still leaves room inside the 30-minute first-contact target. The full sweep runs only on first boot or when forced: at 10x volume one full sweep would be about 400 requests, 15 minutes or more of the budget, on every deploy (HLD §5.3). A written NDR leaves the open feed, which shifts page boundaries, so we track the last `ndr_id`, not the open total. An incremental poll is about 2 requests; a full sweep of 2,000 open NDRs is 40 (about 80–110 s of budget). |
| **TMS webhook** | Receiver triggers an earlier poll. It is never trusted as the only signal. | Drops events. How the webhook is authenticated is unknown (Q10). |
| **TMS writes** | Outbox, then idempotent POST with retry, then reconciliation by shipment read. | Re-attempt rules (today to +3 days, no Sundays, three slots) are checked in code before sending. |
| **TMS pincode check (B2)** | Format checked in code first (6 digits), then the pincode endpoint before every address write. Results cached per pincode for 24 hours. | A bad format never costs a TMS request. Caching saves rate-limit budget. |
| **LLM provider** | One gateway: mask, call, validate against schema, record cost. Static prompt parts cached by the provider where it supports that. | Each model has its own modules in `app/llm/`: completion, usage, errors, retry, prompt, limits and pricing. About one call per customer turn. Templates cover fixed turns so they need no call. |
| **Customer channel** | Adapter interface. A web chat in our own frontend (SD-16): customer messages arrive on our chat API, and our messages reach the browser over SSE. | No external service, credentials or per-message cost. A real deployment would need a way to bring customers to the chat (a link by SMS, or a messaging provider behind the same adapter). |
| **Voice (B1)** | Future scope (SD-17). Not built. Would use the same adapter interface, triggered from the no-reply path. | The provider and the legal question about sending customer audio to a third-party AI are Q9. |

---

## 7. Security and privacy

- **Secrets:** environment variables only (our TMS key and the LLM key). Never in the repo, logs or timeline (see `CLAUDE.md`). Live writes always use our own TMS key. TMS keys that graders pass in through the eval hooks are stored encrypted until 7 days after the last eval call, then deleted (DEV-032). They are never stored in plain text and are scrubbed from logs.
- **PII:** masked before LLM calls and logs (§5.3). Sensitive fields encrypted at rest. Phone numbers looked up by hash.
- **Opt-out:** a permanent suppression list checked by the outbound gate on every message, whether from the agent, a reminder or a human. It is enforced in code, not in the prompt. It takes effect at once, even if the TMS opt-out write fails and is still being retried.
- **No false promises:** prompt rules, templates that cannot make promises, and an output guardrail on every LLM-shaped reply (refund, discount and free-delivery terms in all four languages). When it trips, a safe template goes out instead.
- **Access:** the ops console requires login, with two roles (desk, ops lead). Failed logins are not limited (SD-56, hackathon only). Demo accounts (five desk, one ops lead) are fake, labelled demo-only in the README, and seeded in production too for the hackathon (SD-50). An ops lead can also release another user's takeover and edit brand config (SD-24).  Customers sign in to the web chat with their phone number only (SD-16, hackathon only).
- **Who can see a chat:** whoever signs in with the customer's phone number. Nothing is sent to any phone, so the earlier allow-list of demo numbers is no longer needed (SD-28 no longer applies).
- **Eval hooks:** off unless the env flag is on. When on, they act only on the caller's own sandbox tenant through the key the caller supplies.
- **API docs:** `/docs` and `/openapi.json` are served only when `APP_ENV=development` (the default). Deployments must set `production`.
- **Transport:** HTTPS everywhere, handled by the hosting platform.

---

## 8. Reliability

| Failure | Handling |
|---|---|
| TMS 5xx / timeout | Backoff with jitter, retry limit, then the scheduler retries later. Writes are safe to retry because of the idempotency key. Reads (shipment state, feed pages) retry with backoff too. In the sandbox about 6–14% of reads returned 5xx and all recovered within 3 retries. |
| TMS 429 | Honour `Retry-After`. The per-key limiter keeps us under 30 req/min in the first place. Priority classes keep customer-facing writes moving when the budget is tight. |
| Lost write response | Same key on retry, then reconcile by shipment read (§4.3). |
| Webhook drops events | Polling is the source of truth. |
| Feed order is not what we assumed (an NDR appears below the cursor, or the open total exceeds what we know) | The count and order checks (§6) start a full sweep and raise a console alert. The rolling background sweep finds it anyway within one cycle. No NDR depends on the cursor alone. |
| Restart, or two processes or instances at once, while the rate limit is in force | The window counts and `Retry-After` block are in PostgreSQL, so a restart does not reset the budget and the web and worker processes share one count. An advisory lock keeps a single poller running. |
| Our process restarts | All state lives in PostgreSQL: conversations, timers, outbox. Pending writes and due timers resume on start-up. Eval-hook conversations resume too: the grader's key is read back from `eval_key` on the next message (DEV-032). A request in progress during the restart is lost and has to be sent again. |
| LLM error, timeout or invalid output | One retry, then a clarifying-question template. The conversation never stalls and no write happens on unvalidated data. |
| Two actors on one conversation (agent and human) | Each conversation is processed one turn at a time, under a lease with a fencing token. Takeover switches the mode atomically, and the outbound gate reads the mode fresh on every send, so the agent cannot reply after a human takes over, even mid-turn. |
| A turn crashes while holding the lease | The lease runs out after 60 seconds, and the conversation is picked up again. Writes are safe to repeat because of the idempotency key and the ledger. |
| Customer's browser is offline | Messages wait in the chat inbox and are delivered when the customer next opens the chat. |

---

## 9. Scalability and performance

- **The binding constraint is the TMS rate limit** (30 req/min per key), not our compute. The design reduces TMS calls: no TMS call for first contact, incremental polling (about 2 requests per poll instead of 40 for a full sweep, plus about 3 requests a minute for the background sweep), pincode format checks in code and cached serviceability checks, reconciliation reads only when a result is unclear, and priority scheduling.
- **Pilot scale** (about 2,000 NDRs per sandbox key) fits on one instance with one PostgreSQL database.
- **First limit at 10x:** the rolling sweep of the open feed. 20,000 open NDRs means about 400 pages, so about 130 minutes a cycle within budget instead of 15 (HLD §5.3). The open feed also grows over time, because NDRs stay open after an address update or prepaid switch (SD-10, SD-11). Fixes need TMS Engineering (Q4, Q11, Q15).
- **Path to more scale**, only if needed: run several web instances behind a load balancer, with requests for one eval conversation always routed to the same instance (§4.5); the per-conversation leases and the own-key rate limiter are already shared through PostgreSQL; split the worker into its own process pool; use several TMS keys or a higher negotiated limit (Q11).
- **Cost** (≤ $0.111 per rescue, SD-49) is managed by design. Templates cover fixed turns, there is about one small-model call per customer turn, static prompt parts are cached, and the cost meter tracks cost per conversation so the G1 eval can check the target before go-live.

---

## 10. Deployment

```mermaid
flowchart LR
  DEV["Developer / CI<br/>tests + eval harness"] -->|container image| HOST
  subgraph HOST["Container host (always-on)"]
    WEB["Web process<br/>API, SSE, frontend<br/>(console + customer chat)"]
    WRK["Worker process<br/>poller, scheduler, write-back"]
  end
  HOST --> PG[("Managed PostgreSQL")]
  HOST --> TMSX["TMS sandbox"]
  HOST --> LLMX["LLM provider"]
  USERS["Desk, graders"] -->|HTTPS| WEB
  CUSTX["Customers (browser)"] -->|HTTPS + SSE| WEB
```

- One container image runs as two processes (web and worker), or as a single process in the smallest setup. Both use the same database.
- **Environments:** local and one public demo/pilot environment. Locally, `scripts/setup.sh` creates a project PostgreSQL 18 cluster on port 5433 and `scripts/server.sh` runs both processes; Docker Compose (`docker-compose.yml`, the `Dockerfile`) runs PostgreSQL and, with the `app` profile, the web and worker containers. Configuration comes from environment variables, all listed in `.env.example`.
- **CI** (`.github/workflows/ci.yml`, on pushes to `main` and pull requests): lint, import rules and unit tests; integration tests against PostgreSQL 18 (including the fault-injecting TMS fake and the fault soak); the frontend tests and build. No secrets and no real TMS or LLM calls. The eval harness needs the gold data in `local/` and runs by hand.
- **Why not pure serverless (e.g. Vercel):** the poller, durable timers and long synchronous eval turns (which can wait on `Retry-After`) need an always-on process. Serverless could still host the static console if that is preferred.

---

## 11. Technology stack

*Chosen by the project owner on 2026-12-24. Library-level choices (asyncpg with hand-written SQL, SQL migrations, httpx, argon2) and their trade-offs are in [`docs/lld/README.md`](docs/lld/README.md) §8.*

| Layer | Chosen | Why |
|---|---|---|
| Backend | Python 3.12 + FastAPI (async), Pydantic v2, uvicorn | Async HTTP suits a rate-limited, retry-heavy TMS client. Pydantic validates LLM output against schemas. The eval harness and JSONL data work are natural in Python. |
| TMS HTTP | An async HTTP client with our own limiter and retry layer | Retry, `Retry-After`, idempotency and priority rules are specific enough to write ourselves rather than configure in a generic library. |
| Database | PostgreSQL 18 (asyncpg, hand-written SQL) | One store for relational data, JSON event payloads, durable timers and a job queue (row locking). No separate broker needed at pilot scale. |
| Background work | Worker in the same codebase, reading jobs from PostgreSQL | Fewer moving parts than Celery or Redis. Can be replaced later if needed. |
| Frontend | One React 19 SPA (React Router, Vite, TypeScript), served by the backend, holding both the ops console and the customer web chat (SD-16) | One deploy and one API client for both. Live updates over SSE. |
| Customer channel | WhatsApp-style web chat in the same React frontend as the console (SD-16) | Decided by the project owner: WhatsApp is overkill for the hackathon. No external service, credentials, templates or costs. |
| Realtime | Server-Sent Events | Updates only flow from server to browser. Desk messages go up as normal POSTs. Simpler than WebSockets. |
| LLM | DeepSeek `deepseek-flash`, integrated through one module per feature in `app/llm/` (DEV-031). A model cannot be chosen by configuration until its modules are written ([`docs/lld/06-understanding-llm.md`](docs/lld/06-understanding-llm.md) §3.6). | Low cost per call keeps cost per rescue within target. Prices, limits and error behaviour differ by model, so none is assumed. DeepSeek's JSON mode doesn't enforce a schema, so our own validation decides what is accepted. Only placeholders reach the provider (SD-05). The provider's data-retention terms and data location need legal sign-off for production (Q2). |
| Testing | pytest (unit and integration suites kept independent), hypothesis, a fake TMS that injects 500s, 429s and lost responses, import-linter, ruff; Vitest for the frontend | TMS integration is scored "under failures". |
| Hosting | One container image (the `Dockerfile`) on a container platform with always-on processes and managed PostgreSQL. The platform is not chosen yet (Q12). | Needs a public URL and long-running processes (§10). |

---

## 12. Key design decisions and trade-offs

| Decision | Chosen | Alternatives | Why |
|---|---|---|---|
| Who controls the conversation | Deterministic state machine. The LLM only extracts intent and slots. | Autonomous LLM agent with TMS tools | Guarantees confirm-before-write, one reminder, STOP and no double booking. Cheaper and testable. Trade-off: less flexible with unusual phrasing, which the hidden test conversations may expose. Mitigated by the G1 eval. |
| How replies are written | Per-language templates only, through the guardrail | An LLM-generated reply every turn | Cost, safety, and correct native script (B3). Trade-off: replies sound less natural. |
| When the ledger is checked | Every rule when a write is requested, under a lock on the shipment row; the after-RTO rule again just before each send | Every rule again before each send; at request only | A queued re-attempt must not undo a later RTO (SD-19). The other rules cannot change for a write that was already admitted, because the shipment lock and the unique index stop a second one, and a desk RTO is refused while a re-attempt is pending (SD-53). |
| Pincode cache key | Tenant and pincode | Pincode only | Serviceability may differ between TMS tenants, and eval conversations use graders' own keys. Trade-off: the same pincode may be checked once per tenant. |
| Gate and send | Read the opt-out and takeover state and send in one transaction that locks the message, conversation, then contact | Short read, then send | STOP or a takeover cannot slip between check and send. Every writer must lock the conversation before the contact. A slow network channel would hold a connection for up to 5 s. |
| How NDRs come in | Polling as source of truth, webhook as a hint. Cursor by last `ndr_id` for cheap polls, backed by a count check, an order check and a rolling background sweep | Webhook only; a full sweep every poll; cursor alone | The webhook drops events, and the feed has no time filter. The cursor costs about 2 requests instead of 40, but the order of ids was seen only once in the sandbox, so it cannot be the only mechanism. Trade-off: about 10% of the request budget goes to the background sweep, and a missed NDR can be up to one sweep cycle late. |
| How writes are made | Outbox, stable idempotency key (includes a payload hash), reconcile by read | Call and retry directly | Survives crashes and lost responses without double booking. Trade-off: more steps and states to track. |
| Slot change after booking | Not allowed. One re-attempt write per NDR (SD-13) | Allow one change with a new key | A second write overwrites the slot but leaves two booking entries in the TMS timeline, which graders may read as a double booking. Trade-off: a customer who wants a new slot is handed to ops. |
| Eval-hook writes with an unclear result | Time limit of about 35 s per turn: retry with the same key, then a reconciliation read, then an honest "confirming" reply | Retry later in the background; no limit | Graders check TMS state right after the turn returns. Trade-off: a rare unresolved write is reported as pending instead of finished. |
| Date resolution | Code (IST, +3-day window, no Sundays) | Let the LLM produce the date | A wrong reschedule is the costliest mistake. Code can be tested. |
| Address parsing | Code plus confirm-back. No LLM. | LLM extraction on masked text | Legal rule on addresses. Trade-off: brittle on messy input, which confirm-back and re-asking mitigate. |
| Opt-out enforcement | Suppression list in the outbound gate, per contact | Prompt instruction, or per shipment only | Must be permanent and enforced in code. Exact scope (per contact or per brand) is Q8. |
| Deployment shape | Modular monolith plus PostgreSQL | Microservices; serverless; Redis/Celery | Small team, pilot scale, one rate-limit domain, long-running timers. Trade-off: scaling out later needs a shared limiter and locks. |
| Rate limiting | Window counter per own TMS key in PostgreSQL, with priority classes and a shared `Retry-After` block. In-memory bucket only for grader keys | In-process token bucket for every key; Redis limiter | Web and worker are separate processes sharing one key, and a restart or overlapping deploy would reset an in-memory count and cause 429s. At 30 requests a minute one small database write per request costs nothing, and no new service is needed. Trade-off: the TMS client depends on the database. The window is a fixed clock-minute window, as seen in the sandbox, and the caps keep a margin below 30. |
| Realtime updates | SSE | WebSockets; client polling | Server-to-browser push is all we need. Simpler. |
| Customer channel | WhatsApp-style web chat behind a channel adapter (SD-16, changed twice: Telegram bot, then WhatsApp Cloud API, then web chat) | Telegram bot; WhatsApp Cloud API | Decided by the project owner for the hackathon. Nothing to onboard, no templates, opt-in or 24-hour window, and no cost per message. Trade-off: nothing brings a customer to the chat, so time to first contact depends on the customer opening it, and sign-in by phone number alone is not secure (accepted for the demo only). |
| Channel abstraction | Provider-neutral port: each provider declares its capabilities (can it start a conversation, session window, templates), and the gate applies rules from them (LLD 09, requested by the project owner) | Gate calls the chat code directly | WhatsApp, Telegram or another provider can be added later without touching the conversation engine, composer or gate. Trade-off: one more layer of indirection. A provider that can't start a conversation still needs a link-issuing step and a new first-contact definition (SD-23). |
| Serialising a conversation | Lease row with a fencing token, short transactions (HLD T2) | Session advisory lock; row lock in a long transaction; in-process mutex | An advisory lock or a long transaction holds a pooled connection for a whole turn (up to 35 s in eval), and parallel grader turns would use up the pool. A mutex doesn't work across processes. Trade-off: a crashed turn blocks its conversation for up to 60 s. |
| When a write runs | Inline in the turn first, the outbox as the durable record, the worker retries live writes (HLD T5) | Always through the worker | Graders check TMS state right after the turn returns, and a live customer hears "booked" straight away. |
| Write statuses | Adds *rejected* for a definite 409 or 422. The ledger counts only active or successful writes (HLD T6) | Treat a 4xx as failed | After a 422 the customer must be able to give a corrected value, which is a new payload and a new key. |
| Start-up sweep | Full sweep on first boot or when forced (HLD T15) | Full sweep on every start-up | At 10x a full sweep costs about 400 requests on every deploy. A restart carries on from the stored cursor, and the checks and rolling sweep cover the rest. |
| No-reply waits | Chosen per conversation: eval-started conversations use the 5-minute wait (HLD T17) | One switch for the whole environment | Graders and pilot customers can use the same deployment. |
| Eval key and process count | Key stored encrypted for 7 days after the last eval call; one web process (HLD T18, DEV-032) | Key in memory only (the earlier choice); request counts in PostgreSQL so several processes can run | Restarts are expected during grading. Trade-off: graders' keys are in the database and its backups. |
| Opening language when unknown | English, then switch to whatever the customer replies in (SD-15) | Region from pincode (rejected, SD-14); always ask | A guess from the pincode is not allowed. A wrong first language costs one message. |
| Model integration (DEV-031, SD-49) | One module per feature per model, picked from a registry; prices in code as USD ranges | One provider port switched by configuration, prices in the environment | Price, limits and error behaviour differ by model, so a model cannot be swapped without its code being written and tested. A price change needs a release. |
| Live updates | SSE fed by PostgreSQL `LISTEN`/`NOTIFY`; only the Recorder notifies, ids and no PII in events | Client polling; a message broker | No new component, and the worker's changes reach browsers connected to the web process. A missed stretch is answered with `resync`. |
| Ops sign-in | Server-side sessions (only a token hash stored), argon2 passwords, `Origin` check on writes | Signed tokens held by the browser | A session can be ended at once, and the database holds nothing that can be replayed. |
| Worker health | Both processes write a heartbeat; the web process raises and clears `worker_stale` | An external monitor | A stopped worker is visible on the console without extra infrastructure. |
| Serving the web pages | The web process serves the built files when no route matched | A catch-all route; a separate web server | A catch-all would turn some 404s into 405s. |
| Raw PII purge | A command, dry run by default, masking in place | Delete rows; a scheduled job | It cannot be undone, and its date (pilot end plus 30 days, SD-26) is set when it is run (LLD README §10, R-01). |
| Accuracy measurement | Replay gold samples through the eval API with a fake TMS | Score the model's labels alone | It measures what the customer and the TMS see. |

---

## 13. Assumptions

- A1. Pilot volume is about sandbox scale (about 2,000 NDRs per key), so one instance is enough.
- A2. All date rules use IST.
- A3. The NDR event contains everything needed for first contact (name, phone, address, reason, language), so no extra TMS read is needed.
- A4. The TMS honours an `Idempotency-Key` for long enough to cover our retry window. The retention window is HLD question H6; any retry more than 30 minutes after the first attempt reads shipment state first.
- A5. Ops console users are internal Dellivery staff who may see unmasked customer data. The masking rule applies to LLM prompts and logs, not to the console.
- A6. The pilot customer channel is a web chat in our own frontend, and customers sign in with their phone number only (SD-16). Nothing is sent to any phone number.
- A7. Once a write for an action succeeds, it is final within that conversation. Any later change goes to a human (SD-13). STOP adds only the opt-out write (SD-41). Desk users can't change a booking either (SD-24). After a booked re-attempt the agent still makes a prepaid switch (SD-54). After an RTO nothing more is written (SD-19), except the opt-out (SD-20).
- A8. A new failure on a shipment arrives as a new NDR, handled as a fresh case (SD-07).
- A9. After a prepaid switch or an address update the TMS handles the shipment's status and the next attempt; we write nothing more (SD-10, SD-11).

---

## 14. Open questions

| # | Question | Affects |
|---|---|---|
| Q1 | *Answered by SD-49 and SD-01:* LLM token prices are in the model's pricing module, in US dollars, as ranges; web chat messages cost nothing; voice is not built. "Rescued" is SD-01. | Cost meter, metrics |
| Q2 | *Answered by SD-05:* placeholders may go to a third-party LLM, real values may not. Still open: is a zero-data-retention agreement with the LLM provider needed for production? | LLM provider |
| Q3 | *Answered by SD-16:* the customer channel is a web chat in our own frontend, so there is no start link to issue and no opt-in to collect. | Channel adapters, time to first contact |
| Q4 | *Answered:* the feed has no time filter or sort. In the sandbox `ndr_id` was ascending, so we poll by last `ndr_id` as a cheap first step, backed by checks (§6, Q15). | Ingestion |
| Q5 | *Answered by SD-12:* reminder 12 hours after the opening message, handover to ops 12 hours after the reminder. Configurable; 5 minutes each in the eval setup. | Scheduler |
| Q6 | *Answered by SD-13:* no slot change after a booking. | Write-back rules |
| Q7 | *Answered by SD-11:* no re-attempt after an address update; the TMS handles the next attempt. | Address flow |
| Q8 | Does opt-out apply per customer across all brands, or per shipment or brand? | Suppression list |
| Q9 | Voice (B1) is future scope (SD-17). If built later: which provider, can audio go to a third-party speech service, and does the call come before or after the reminder? | Voice adapter, no-reply flow |
| Q10 | How is the TMS webhook authenticated? | Webhook receiver |
| Q11 | Production rate limits and number of keys after the pilot | Scaling path |
| Q12 | Hosting choice and uptime commitment for the live instance | Deployment |
| Q13 | *Answered:* the eval setup shortens both waits to 5 minutes (SD-12), and a reminder the agent sends on its own waits for pickup and comes first in the next eval response (HLD §4.1). | Scheduler, eval hooks |
| Q14 | *Answered by SD-09 and SD-41:* STOP writes the opt-out only, in every case. | STOP flow |
| Q15 | Does production guarantee that new NDRs get a higher `ndr_id` than every existing one, across all brands and for late or back-filled events? Ask TMS Engineering. The design does not depend on the answer, but it sets how often the background sweep must run. | Ingestion, sweep interval |
| Q16 | *No longer applies:* WhatsApp was dropped (SD-16). | — |
