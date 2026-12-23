# Architecture: Dellivery NDR Rescue Agent

**Status:** Proposed (greenfield, nothing built yet). The technology stack in §11 is a recommendation and still needs the project owner's sign-off.
**Source of requirements:** [`PROJECT_REQUIREMENTS.md`](PROJECT_REQUIREMENTS.md) (requirement IDs M1–M6, G1–G2, B1–B3) and [`docs/discovery.md`](docs/discovery.md).
**Scope of this document:** system structure, components, data flows and key decisions. It does not cover API contracts, database schemas or code-level design.

---

## 1. System overview and approach

The system watches the Dellivery TMS for failed delivery attempts (NDRs). It contacts each customer on a chat channel in their language, works out a fix (new slot, corrected address, prepaid switch, or a confirmed RTO), writes the outcome back to the TMS, and gives the NDR desk a live console with human takeover and metrics.

**Approach: a modular monolith built around a deterministic conversation engine, with the LLM used only to understand messages.**

| Principle | What it means here | Why |
|---|---|---|
| **Code decides, the LLM interprets** | A state machine per reason code owns the flow: what to ask, when to confirm, when to write, when to stop. The LLM only turns a customer message into a structured intent and slots. | Confirm-before-write, one reminder, no double booking, STOP and no-promise rules must hold every time, not most of the time. The rules can then be tested. Fewer LLM calls also keeps cost under ₹10 per rescue. |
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
    TC["TMS client<br/>per-key rate limiter, retry, pagination"]
    COST["Cost meter"]
    API["HTTP API<br/>console, chat, eval hooks"]
    RT["Realtime push (SSE)"]
  end

  DB[("PostgreSQL<br/>NDRs, conversations, messages,<br/>timeline, outbox, cost")]
  LLM["Hosted LLM<br/>(masked text only)"]
  CH["Customer channel<br/>web chat; Telegram/Twilio optional;<br/>voice (B1)"]
  CON["Ops console (browser)"]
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
| **TMS client** | The only path to the TMS. A token bucket per API key (30 req/min) with priority classes (customer-facing writes first, then first-contact work, then polling, then reconciliation reads). Honours `Retry-After`. Exponential backoff with jitter on 5xx. Walks pagination. Attaches `Idempotency-Key` on writes. Keeps keys out of logs. | TMS |
| **Ingestion** | Polls open NDRs on a schedule, deduplicates by `ndr_id`, stores new events and works out each one's first-contact deadline (`attempted_at` + 30 min). A webhook event only triggers an earlier poll. Notices when an NDR closes in the TMS and ends its conversation. | TMS client, DB, Scheduler |
| **Scheduler** | Durable timers stored in the DB: a first-contact queue ordered by time left to the deadline, the single reminder after no reply, escalation to the ops queue after the reminder, and retries of pending writes. | DB, Orchestrator |
| **Conversation orchestrator** | Runs one conversation at a time per shipment (serialised per conversation). Picks the flow from the reason code and brand config. Moves the state machine (collect, then validate, then confirm back, then write, then close). Handles interrupts in any state: STOP, abuse, refusal, discount or refund request, off-topic. Hands control to a human on takeover. | Understanding, Domain rules, Write-back, Reply composer, DB |
| **Understanding (NLU)** | Detects language and script (Unicode script first, the LLM for English vs Hinglish). Masks PII. Calls the LLM for a structured intent and slots, validated against a schema. Catches STOP and clear abuse with code before any LLM call. Skips the LLM entirely for address text (§5.3). | LLM, Cost meter |
| **Domain rules** | Turns relative dates ("parso", "day after tomorrow", weekday names) into IST dates. Enforces today to +3 days, no Sundays, three slots. Checks the pincode format, then serviceability through the TMS (results cached). Parses address replies. Applies per-brand allowed actions, tone and languages (G2). | TMS client |
| **Write-back** | Turns a confirmed outcome into a TMS write. Records it in the outbox before sending, derives a stable idempotency key, retries, and on an unclear result reads shipment state to reconcile. Records every step on the timeline. At most one write per action type per NDR. | TMS client, DB |
| **Reply composer** | Builds outbound text from per-language templates (English, Hinglish, Hindi in Devanagari, Tamil) in the brand's tone. Puts real values back in place of placeholders only after any LLM step. Runs the output guardrail (no refunds, discounts or free-delivery promises; no leaked placeholders) and falls back to a safe template when it trips. | Outbound gate |
| **Outbound gate** | The last check before anything reaches a customer. Blocks every message to opted-out customers, stops agent messages while a human has taken over, and enforces "one reminder only". | Channel adapters |
| **Channel adapters** | One interface over the customer channels. Web chat is the default (the WhatsApp stand-in). Telegram or Twilio sandbox and outbound voice (B1) plug in behind the same interface. | Customer |
| **HTTP API + realtime** | Endpoints for the ops console (list, filters, conversation view, takeover, metrics), the customer web chat, the TMS webhook receiver and the eval hooks (only when the env flag is on). Pushes live updates to the console and chat over Server-Sent Events. | All of the above |
| **Ops console** | Browser app for the desk and the Ops Head: live conversation list with filters, conversation and timeline view, takeover and hand-back, metrics (contacted, resolved, rescued %, time to first contact, time to resolve, cost metrics from §2.1 of the requirements). | HTTP API |
| **Cost meter** | Records the cost of every LLM call, message and voice minute against its conversation, using unit prices from config (prices TBD). Feeds console metrics and the eval harness. | DB |
| **Eval harness (G1)** | Offline runner that replays the 300 sample conversations through the same agent code against a TMS (sandbox or a fake that injects faults), scores outcomes against the gold labels and reports cost metrics. Not part of the live request path. | HTTP API or the agent code directly |

---

## 4. Key workflows

### 4.1 NDR ingestion to first contact

1. The poller pages through open NDRs. A webhook `ndr.created` only triggers an earlier poll.
2. New `ndr_id`s are stored with a first-contact deadline. Duplicates are ignored.
3. The scheduler picks NDRs in order of time left to the deadline. NDRs that can still make the 30-minute target come first.
4. The orchestrator opens a conversation. The opening language comes from `preferred_language`. When that is null (about 31% of events), it comes from the region (pincode prefix to state: Tamil Nadu means Tamil, UP/Bihar means Hindi, the rest of the North means Hinglish), with English as the fallback.
5. The opener template for the reason code goes out through the outbound gate. First contact needs **no TMS request**, because the NDR event already holds what we need. The 30-minute target therefore depends mainly on how fast polling picks up new NDRs.

### 4.2 Customer turn to confirmed write-back

```mermaid
sequenceDiagram
  autonumber
  participant C as Customer (chat)
  participant O as Orchestrator
  participant N as Understanding
  participant L as LLM
  participant R as Domain rules
  participant W as Write-back
  participant T as TMS

  C->>O: "Main ghar pe nahi tha, parso subah theek hai"
  O->>N: message (+ conversation state)
  N->>N: detect language, mask PII, check STOP/abuse in code
  N->>L: masked text + state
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
2. Write-back retries with the **same** idempotency key, which the TMS uses to dedupe, with backoff and `Retry-After` respected.
3. If the result is still unclear after the retry limit, it reads shipment state. If the change is there, the write is marked *reconciled*. If not, it is retried later by the scheduler. If it keeps failing, it goes to the ops queue.
4. The same logical action never gets a new key. Our own ledger also refuses a second write of the same action type for the same NDR, so a customer changing their mind after a write cannot cause a double booking by accident (see open question Q6).

### 4.4 Other flows

| Flow | Behaviour |
|---|---|
| **Address issue** | Collect line1, landmark and pincode. Check the pincode format, then serviceability. On failure, ask again (11 gold cases start with a bad pincode). Confirm the full address back, then write the address (followed by a re-attempt if needed, see Q7). |
| **COD not ready** | Offer the prepaid switch only. Write the payment-mode change, and the TMS sends the payment link. No discounts. |
| **Refused / "never ordered"** | Do not argue. Confirm once, then write RTO. |
| **STOP** | Caught in code before the LLM. Write opt-out to the TMS, add the customer to the suppression list, send one confirmation, then the outbound gate blocks everything that follows. |
| **Abuse** | Close politely and offer the ops contact. No write-back. Flagged in the console. |
| **Off-topic / discount or refund ask** | Steer back to the delivery, or decline and offer a re-attempt or a return. The output guardrail backs this up. |
| **No reply** | The scheduler sends exactly one reminder, then escalates to the ops queue. Voice (B1) can sit in this path (order TBD, Q9). |
| **Human takeover** | A desk user takes a conversation. The agent stops sending, and the user's messages go through the same outbound gate. Any write the human makes goes through the same idempotent write-back path and is recorded on the timeline. The user can hand back to the agent. |
| **NDR closed in the TMS mid-conversation** | Ingestion sees the status change. The orchestrator ends the conversation and no write is made. |

### 4.5 Eval hooks (hackathon, behind an env flag)

- **Start conversation:** load the NDR for the given AWB using the caller's TMS key, open a conversation and return the opener messages.
- **Send message:** run the full customer turn from §4.2 **synchronously**, including any TMS write-back and its retries, then return the agent's replies.
- The caller's TMS key gets its own rate-limiter bucket. It is kept only as long as the conversation needs it and is never logged.

---

## 5. Data architecture

### 5.1 Data model (conceptual)

| Entity | Key fields | Relationships |
|---|---|---|
| **NDR event** | ndr_id, awb, brand, reason_code, attempt_no, attempted_at, payment_mode, cod_amount, first-contact deadline, TMS status | Belongs to a Shipment and a Customer contact. Has zero or one active Conversation. |
| **Shipment** | awb, last known TMS status | Has many NDR events and Timeline events. |
| **Customer contact** | contact id, phone (stored encrypted, with a hash for lookup), name, preferred / detected language, opted-out flag | Has many NDR events. Opt-out applies to the contact, not only the shipment (Q8). |
| **Conversation** | id, ndr_id, state, language and script, mode (agent / human), assigned desk user, reminder sent, outcome, opened / resolved times | Has many Messages, Write actions and Cost records. |
| **Message** | conversation, direction, author (customer / agent / human), text, language, sent time | Belongs to a Conversation. |
| **Write action (outbox)** | conversation, action type, payload, idempotency key, status (pending / sent / confirmed / reconciled / failed), attempt count | Belongs to a Conversation. Has Timeline events. |
| **Timeline event** | awb, type, source (ingestion / agent / human / TMS), time, masked details | Append-only. Belongs to a Shipment. |
| **Cost record** | conversation, component (LLM / message / voice), units, cost | Belongs to a Conversation. |
| **Brand config (G2)** | brand, tone, allowed actions, languages | Applies to NDR events of that brand. |
| **Ops user** | username, role (desk / ops lead) | Takes over Conversations. |

```mermaid
erDiagram
  SHIPMENT ||--o{ NDR_EVENT : has
  CUSTOMER_CONTACT ||--o{ NDR_EVENT : receives
  BRAND_CONFIG ||--o{ NDR_EVENT : governs
  NDR_EVENT ||--o| CONVERSATION : "rescued via"
  CONVERSATION ||--o{ MESSAGE : contains
  CONVERSATION ||--o{ WRITE_ACTION : produces
  CONVERSATION ||--o{ COST_RECORD : incurs
  SHIPMENT ||--o{ TIMELINE_EVENT : records
  WRITE_ACTION ||--o{ TIMELINE_EVENT : logs
  OPS_USER ||--o{ CONVERSATION : "takes over"
```

### 5.2 Data ownership

- **The TMS owns** shipment state and NDR facts. We keep a copy for the console and for scheduling, and reconcile against the TMS when unsure.
- **We own** conversations, messages, the outbox, the timeline, cost records, brand config and the suppression list.
- **Metrics** (contacted, resolved, rescued %, time to first contact, time to resolve, cost per attempt, effective cost per rescue) are computed from our own records. Pilot volume does not need a separate analytics store.

### 5.3 PII flow

```mermaid
flowchart LR
  IN["Customer message<br/>(raw)"] --> DBR[("DB: raw text,<br/>access-controlled")]
  IN --> MASK["PII masker<br/>phone, name, pincode, address to placeholders"]
  MASK --> LLM["Hosted LLM"]
  LLM --> OUT["Structured intent<br/>(placeholders only)"]
  OUT --> HYD["Fill real values back in<br/>(in our service)"]
  HYD --> CUST["Reply to customer"]
  MASK --> LOGS["Logs + timeline<br/>(masked only)"]
```

- Names, phone numbers, pincodes and address text are replaced with placeholders before any LLM call and before anything is written to logs. A redaction filter on the logger is a second line of defence.
- **Address text never goes to the LLM.** While the conversation is collecting an address, the reply is parsed by code (pincode pattern, landmark markers such as "near", "ke paas", "opp", Tamil equivalents, the rest taken as line1). Confirming back to the customer catches parsing mistakes. This follows the legal rule (no customer addresses to third-party AI), at the cost of a less flexible parser.
- Raw PII is kept only in the database (encrypted where it is sensitive) and shown only to authenticated desk users.

---

## 6. Integration architecture

| Integration | Pattern | Notes |
|---|---|---|
| **TMS NDR feed** | Scheduled paginated polling (50 per page). Dedupe by `ndr_id`. | Polling all open NDRs costs about one request per 50 NDRs, out of 30 per minute. Whether the feed can be filtered or sorted by time is TBD (Q4). That decides how cheap incremental polling can be. |
| **TMS webhook** | Receiver triggers an earlier poll. It is never trusted as the only signal. | Drops events. How the webhook is authenticated is unknown (Q10). |
| **TMS writes** | Outbox, then idempotent POST with retry, then reconciliation by shipment read. | Re-attempt rules (today to +3 days, no Sundays, three slots) are checked in code before sending. |
| **TMS pincode check** | Checked before every address write. Results cached per pincode. | Caching saves rate-limit budget. Cache lifetime TBD. |
| **LLM provider** | One gateway: mask, call, validate against schema, record cost. Static prompt parts cached by the provider where it supports that. | Provider TBD (§11). About one call per customer turn. Templates cover fixed turns so they need no call. |
| **Customer channel** | Adapter interface. Web chat in the pilot. | How a customer first gets the web-chat link in real use is TBD (Q3). Real WhatsApp Business is out of scope. |
| **Voice (B1)** | Same adapter interface, triggered from the no-reply path. | Telephony and speech provider TBD. Sending customer audio to a third-party AI raises the same legal question as text (Q9). |

---

## 7. Security and privacy

- **Secrets:** environment variables only. Never in the repo, logs or timeline (see `CLAUDE.md`). TMS keys that graders pass in through the eval hooks are kept in memory or encrypted, and are scrubbed from logs.
- **PII:** masked before LLM calls and logs (§5.3). Sensitive fields encrypted at rest. Phone numbers looked up by hash.
- **Opt-out:** a permanent suppression list checked by the outbound gate on every message, whether from the agent, a reminder, voice or a human. It is enforced in code, not in the prompt.
- **No false promises:** prompt rules, templates that cannot make promises, and an output guardrail on every LLM-shaped reply (refund, discount and free-delivery terms in all four languages). When it trips, a safe template goes out instead.
- **Access:** the ops console requires login, with two roles (desk, ops lead). Demo accounts are fake and labelled demo-only in the README. Customer chat sessions use an unguessable per-conversation token.
- **Eval hooks:** off unless the env flag is on. When on, they act only on the caller's own sandbox tenant through the key the caller supplies.
- **Transport:** HTTPS everywhere, handled by the hosting platform.

---

## 8. Reliability

| Failure | Handling |
|---|---|
| TMS 5xx / timeout | Backoff with jitter, retry limit, then the scheduler retries later. Writes are safe to retry because of the idempotency key. |
| TMS 429 | Honour `Retry-After`. The per-key limiter keeps us under 30 req/min in the first place. Priority classes keep customer-facing writes moving when the budget is tight. |
| Lost write response | Same key on retry, then reconcile by shipment read (§4.3). |
| Webhook drops events | Polling is the source of truth. |
| Our process restarts | All state lives in PostgreSQL: conversations, timers, outbox. Pending writes and due timers resume on start-up. |
| LLM error, timeout or invalid output | One retry, then a clarifying-question template. The conversation never stalls and no write happens on unvalidated data. |
| Two actors on one conversation (agent and human) | Each conversation is processed one turn at a time. Takeover switches the mode atomically, so the agent cannot reply after a human takes over. |

---

## 9. Scalability and performance

- **The binding constraint is the TMS rate limit** (30 req/min per key), not our compute. The design reduces TMS calls: no TMS call for first contact, cached pincode checks, reconciliation reads only when a result is unclear, and priority scheduling.
- **Pilot scale** (about 2,000 NDRs per sandbox key) fits on one instance with one PostgreSQL database.
- **Path to more scale**, only if needed: run several web instances behind a load balancer; move the rate limiter and per-conversation locks to a shared store (Redis or PostgreSQL); split the worker into its own process pool; use several TMS keys or a higher negotiated limit (TBD with TMS Engineering).
- **Cost** (≤ ₹10 per rescue) is managed by design. Templates cover fixed turns, there is about one small-model call per customer turn, static prompt parts are cached, and the cost meter tracks cost per conversation so the G1 eval can check the target before go-live.

---

## 10. Deployment

```mermaid
flowchart LR
  DEV["Developer / CI<br/>tests + eval harness"] -->|container image| HOST
  subgraph HOST["Container host (always-on)"]
    WEB["Web process<br/>API, SSE, static console + chat"]
    WRK["Worker process<br/>poller, scheduler, write-back"]
  end
  HOST --> PG[("Managed PostgreSQL")]
  HOST --> TMSX["TMS sandbox"]
  HOST --> LLMX["LLM provider"]
  USERS["Customers, desk, graders"] -->|HTTPS| WEB
```

- One container image runs as two processes (web and worker), or as a single process in the smallest setup. Both use the same database.
- **Environments:** local (Docker Compose with the app and PostgreSQL) and one public demo/pilot environment. Configuration comes from environment variables, which are listed in `.env.example` as they are added.
- **CI:** run the tests (including the fault-injecting TMS fake) and optionally the eval harness on each pull request.
- **Why not pure serverless (e.g. Vercel):** the poller, durable timers and long synchronous eval turns (which can wait on `Retry-After`) need an always-on process. Serverless could still host the static console if that is preferred.

---

## 11. Recommended technology stack

*Recommendations only. Not yet confirmed by the project owner.*

| Layer | Recommendation | Why |
|---|---|---|
| Backend | Python + FastAPI (async) | Async HTTP suits a rate-limited, retry-heavy TMS client. Pydantic validates LLM output against schemas. The eval harness and JSONL data work are natural in Python. |
| TMS HTTP | An async HTTP client with our own limiter and retry layer | Retry, `Retry-After`, idempotency and priority rules are specific enough to write ourselves rather than configure in a generic library. |
| Database | PostgreSQL | One store for relational data, JSON event payloads, durable timers and a job queue (row locking). No separate broker needed at pilot scale. |
| Background work | Worker in the same codebase, reading jobs from PostgreSQL | Fewer moving parts than Celery or Redis. Can be replaced later if needed. |
| Frontend | React SPA (Vite), served by the backend | One deploy for the console and the customer web chat. Live updates over SSE. |
| Realtime | Server-Sent Events | Updates only flow from server to browser. Customer and desk messages go up as normal POSTs. Simpler than WebSockets. |
| LLM | A small, low-cost hosted model with structured (tool/JSON) output and good Hindi and Tamil, e.g. Claude Haiku 5.5. Final choice to come from G1 eval results. | Keeps cost per rescue within target. Structured output fits the "LLM interprets, code decides" approach. The provider's data-retention terms need legal sign-off (Q2). |
| Testing | pytest with a fake TMS that injects 500s, 429s and lost responses | TMS integration is scored "under failures". |
| Hosting | A container platform with always-on processes and managed PostgreSQL (e.g. Render, Railway, Fly.io). Exact host TBD. | Needs a public URL and long-running processes (§10). |

---

## 12. Key design decisions and trade-offs

| Decision | Chosen | Alternatives | Why |
|---|---|---|---|
| Who controls the conversation | Deterministic state machine. The LLM only extracts intent and slots. | Autonomous LLM agent with TMS tools | Guarantees confirm-before-write, one reminder, STOP and no double booking. Cheaper and testable. Trade-off: less flexible with unusual phrasing, which the hidden test conversations may expose. Mitigated by the G1 eval. |
| How replies are written | Per-language templates, with LLM phrasing only where templates don't fit, always through the guardrail | An LLM-generated reply every turn | Cost, safety, and correct native script (B3). Trade-off: replies sound less natural. |
| How NDRs come in | Polling as source of truth, webhook as a hint | Webhook only | The webhook drops events. Trade-off: polling uses rate-limit budget. |
| How writes are made | Outbox, stable idempotency key, reconcile by read | Call and retry directly | Survives crashes and lost responses without double booking. Trade-off: more steps and states to track. |
| Date resolution | Code (IST, +3-day window, no Sundays) | Let the LLM produce the date | A wrong reschedule is the costliest mistake. Code can be tested. |
| Address parsing | Code plus confirm-back. No LLM. | LLM extraction on masked text | Legal rule on addresses. Trade-off: brittle on messy input, which confirm-back and re-asking mitigate. |
| Opt-out enforcement | Suppression list in the outbound gate, per contact | Prompt instruction, or per shipment only | Must be permanent and enforced in code. Exact scope (per contact or per brand) is Q8. |
| Deployment shape | Modular monolith plus PostgreSQL | Microservices; serverless; Redis/Celery | Small team, pilot scale, one rate-limit domain, long-running timers. Trade-off: scaling out later needs a shared limiter and locks. |
| Rate limiting | In-process token bucket per TMS key with priority classes | Shared Redis limiter | Enough on one instance. Moves to a shared store only when we scale out. |
| Realtime updates | SSE | WebSockets; client polling | Server-to-browser push is all we need. Simpler. |
| Customer channel | Web chat behind a channel adapter | Real WhatsApp Business | Onboarding is out of scope. The adapter keeps WhatsApp, Telegram, Twilio and voice open for later. |
| Opening language when unknown | Region from pincode prefix, then switch to whatever the customer replies in | Always English; always ask | Follows the client's regional language rules. A wrong first guess costs one message. |

---

## 13. Assumptions

- A1. Pilot volume is about sandbox scale (about 2,000 NDRs per key), so one instance is enough.
- A2. All date rules use IST.
- A3. The NDR event contains everything needed for first contact (name, phone, address, reason, language), so no extra TMS read is needed.
- A4. The TMS honours an `Idempotency-Key` for long enough to cover our retry window. The exact retention window is unknown.
- A5. Ops console users are internal Dellivery staff who may see unmasked customer data. The masking rule applies to LLM prompts and logs, not to the console.
- A6. A web chat link stands in for WhatsApp delivery in the pilot.
- A7. Once a write for an action succeeds, it is final within that conversation. Any later change goes to a human.

---

## 14. Open questions

| # | Question | Affects |
|---|---|---|
| Q1 | Exact "rescued" criteria, and the unit prices for LLM tokens, messages and voice minutes (requirements §2.1) | Cost meter, metrics, model choice |
| Q2 | Does the legal rule allow masked text to go to a third-party LLM, and is a zero-data-retention agreement needed? Does it also cover address text the customer types in chat? | Understanding, LLM provider |
| Q3 | How does a customer receive the first message or chat link in a real rollout (SMS, WhatsApp template)? | Channel adapters, time to first contact |
| Q4 | Does the NDR feed support time filtering or ordering, so we can poll incrementally? | Ingestion cost against the 30-minute SLA |
| Q5 | How long to wait before the one reminder, and before escalating to ops? | Scheduler |
| Q6 | May a customer change a slot after a successful re-attempt write, and if so, how is that done without counting as a double booking? | Write-back rules |
| Q7 | After an address update, is a separate re-attempt write always required, and with which date and slot? | Address flow |
| Q8 | Does opt-out apply per customer across all brands, or per shipment or brand? | Suppression list |
| Q9 | Voice (B1): which provider, can audio go to a third-party speech service, and does the call come before or after the reminder? | Voice adapter, no-reply flow |
| Q10 | How is the TMS webhook authenticated? | Webhook receiver |
| Q11 | Production rate limits and number of keys after the pilot | Scaling path |
| Q12 | Hosting choice and uptime commitment for the live instance | Deployment |
| Q13 | Through the eval hooks, how do graders test the no-reply path, given the hooks have no way to advance time? | Scheduler, eval hooks |
