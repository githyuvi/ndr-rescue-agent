# LLD 10: HTTP API, frontend shell and eval harness

Covers the ops console, the customer web chat, auth, the eval hooks, SSE, metrics, health, the frontend and the eval harness. Implements ARCHITECTURE.md §4.5 (eval hooks), §6.2 (interfaces), §7 (access) and requirements M5 and G1. Decisions applied: SD-01 to SD-03, SD-06 and SD-23 (metric definitions), SD-16 (web chat, sign-in by phone number only), SD-24 (desk rights), SD-31 (eval conversations in the metrics), SD-45 (chat sign-in guessing), SD-49 (costs in USD), SD-50 (demo users), SD-58 (unfamiliar reason codes) and SD-62 (off-topic closes in the metrics). Code: `app/api/`, `app/web.py`, `frontend/`, `eval_harness/`.

All routes are FastAPI routers in `app/api/`. `app/web.py` builds the services and mounts the routers. The web process runs **one** uvicorn worker (T18), because a grader key's rate limit is counted in that process's memory. The same process serves the one React frontend (§3.12), which holds both the ops console and the customer chat (SD-16). It listens on `WEB_HOST:WEB_PORT` (default `127.0.0.1:8000`; `0.0.0.0` in a container).

## 1. Data structures

### 1.1 Auth

```python
class OpsUser(BaseModel, frozen=True): id: int; username: str; role: Literal["desk", "ops_lead"]
class LoginRequest(BaseModel):  username: str = Field(min_length=1, max_length=64); password: SecretStr = Field(max_length=256)
class ChatLoginRequest(BaseModel): phone: str = Field(max_length=20)
CustomerSessionRow: tenant_ref, phone_hash, expires_at          # app/db/repos/access.py

OPS_COOKIE  = "ndr_session"   # HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=43200 (12 h)
CHAT_COOKIE = "ndr_chat"      # same flags; Max-Age=604800 (7 days)
```

Both cookies hold `secrets.token_urlsafe(32)` and are always `Secure`. The database stores only `sha256(token)`: ops sessions in `ops_session`, customer sessions in `customer_session` (01 §1.1, README L5). A customer session has no password behind it, by the project owner's decision (SD-16).

### 1.2 Response models

```python
class ConversationSummary(BaseModel):
    id: str; ndr_id: str; awb: str; brand: str; channel: str
    reason_code: str                           # as the TMS sent it: any text
    understood_reason: ReasonReading | None    # what the agent made of it; null for a code of ours, or before first contact (SD-58)
    language: str | None; state: State; mode: Mode; assigned_to: int | None      # an ops_user id
    outcome: Outcome | None; needs_ops: bool; needs_ops_reason: str | None
    is_new: bool; deadline_at: datetime; first_contact_at: datetime | None; last_message_at: datetime | None
    cost_usd: CostRange | None; version: int; updated_at: datetime

class ConversationDetail(ConversationSummary):
    customer: CustomerView        # {name, phone, preferred_language, opted_out}: raw, console only [Arch A5]
    ndr: NdrView                  # attempt_no, attempted_at, courier_remark, payment_mode, cod_amount, address, items
    messages: list[MessageView]; writes: list[WriteActionView]
    pending_details: dict         # the draft (05 §1.3) as JSON
    tries: dict[str, int]; stop_plan: StopPlan | None

class MessageView(BaseModel):
    id: str; direction: str; author: str; text: str | None; language: str | None
    kind: str; delivery: str; block_reason: str | None; at: datetime

class WriteActionView(BaseModel):
    id: str; action: Action; payload: dict; status: WriteStatus; reject_code: str | None
    attempts: int; replayed: bool; source: str; created_at: datetime; settled_at: datetime | None

class TimelineEventView(BaseModel): id: int; awb: str; type: str; source: str; at: datetime; details: dict
class ConversationPage(BaseModel): items: list[ConversationSummary]; next_cursor: str | None
class TimelinePage(BaseModel):     items: list[TimelineEventView]; next_cursor: str | None
class AlertView(BaseModel):        kind: str; since: datetime; detail: dict
class ModeView(BaseModel):         mode: Mode; assigned_to: int | None; version: int
class WriteAccepted(BaseModel):    write_id: str; status: WriteStatus
class BrandConfigView(BrandConfig): updated_at: datetime; updated_by: str | None
# metrics: a JSON object, §3.6

# customer chat
class ThreadRow(BaseModel):   id: str; brand: str; item: str; open: bool; mode: str; last_text: str | None; last_at: datetime | None; unread: int
class ChatMessage(BaseModel): id: str; mine: bool; from_desk: bool; text: str; at: datetime      # mine: written by the customer; from_desk: author is a desk user (SD-82)
class MessagePage(BaseModel): items: list[ChatMessage]; next_cursor: str | None
```

### 1.3 Request models

All request bodies use `hide_input_in_errors=True`, so a validation error never echoes the input.

```python
class DeskMessage(BaseModel):       text: str = Field(min_length=1, max_length=1000)      # whitespace stripped
class DeskActionRequest(BaseModel):
    action: str = Field(max_length=20)       # reattempt | address | prepaid | rto | opt_out (05 §3.10)
    payload: dict = {}       # per action: {date, slot} | {line1, landmark, city?, pincode} | {} | {reason?} | {}
class OpsResolvedRequest(BaseModel): note: str = Field(max_length=RESOLVE_NOTE_MAX)
# PUT /api/brands/{brand}: a JSON object validated as BrandPatch (07 §1.4)
class ChatSend(BaseModel): client_message_id: UUID; text: str = Field(min_length=1, max_length=2000)
class ChatRead(BaseModel): up_to_message_id: str = Field(max_length=64)
class EvalStartRequest(BaseModel): awb: str = Field(min_length=1, max_length=40); tms_api_key: SecretStr = Field(min_length=1, max_length=200)
class EvalStartResponse(BaseModel): conversation_id: str; messages: list[EvalText]
class EvalMessageRequest(BaseModel): text: str = Field(max_length=2000)
class EvalMessageResponse(BaseModel): messages: list[EvalText]
class EvalText(BaseModel): text: str
```

The eval bodies are exactly as the hackathon fixes them (Req §10.2). FastAPI's automatic 422 is replaced by a 400 `BAD_REQUEST` in the TMS-style envelope, with each failing field and its error type (T12).

## 2. Method signatures: endpoints

Bodies are JSON in UTF-8. Timestamps are ISO-8601; re-attempt dates are `YYYY-MM-DD` in IST. Ids are opaque strings.

`ops` means a valid ops session. `assigned` means `mode = human` and `assigned_to = user`. `customer` means a valid chat session whose phone matches the conversation's contact. Every console route also has the origin check (§3.3).

**Ops console**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/auth/login` | — | 204 and cookie | 401 `BAD_CREDENTIALS`, 403 `BAD_ORIGIN`. No lockout (SD-56). |
| `POST /api/auth/logout` | ops | 204 | — |
| `GET /api/auth/me` | ops | `OpsUser` | 401 `UNAUTHENTICATED` |
| `GET /api/conversations` | ops | `ConversationPage` (filters §3.8; `limit` 1–100, default 50) | 400 `BAD_CURSOR` |
| `GET /api/conversations/{id}` | ops | `ConversationDetail` | 404 `NOT_FOUND` |
| `GET /api/shipments/{awb}/timeline` | ops | `TimelinePage` (`limit` 1–200, default 100) | 404 `NOT_FOUND`, 400 `BAD_CURSOR` |
| `POST /api/conversations/{id}/takeover` | ops, `If-Match` | 200 `ModeView` | 409 `TAKEN_BY_OTHER`, `VERSION_CONFLICT`; 428 `IF_MATCH_REQUIRED`; 400 `BAD_REQUEST` (If-Match not a number) |
| `POST /api/conversations/{id}/handback` | assigned, or ops lead (SD-24) | 200 `ModeView` | 403 `NOT_ASSIGNED` |
| `POST /api/conversations/{id}/messages` | assigned | 201 `MessageView` | 403 `NOT_ASSIGNED`; 409 `OPTED_OUT`, `MESSAGE_BLOCKED`; 422 `GUARDRAIL_BLOCKED` (with `term`) |
| `POST /api/conversations/{id}/actions` | assigned, or ops lead | 202 `WriteAccepted` | 403 `NOT_ASSIGNED`; 422 `VALIDATION_FAILED`; 409 `LEDGER_REFUSED` (`ALREADY_BOOKED`, `AFTER_RTO`, `DUPLICATE`, `REATTEMPT_PENDING` for an RTO while a re-attempt is pending (SD-53), or already opted out), `CONVERSATION_BUSY`; 404 |
| `POST /api/conversations/{id}/ops-resolved` | ops | 200 | 404 |
| `GET /api/metrics` | ops | metrics (`from`, `to`, `brand?`, `channel?`) | 400 `BAD_RANGE` |
| `GET /api/alerts` | ops | `[AlertView]` | — |
| `GET /api/brands` | ops | `[BrandConfigView]` | — |
| `PUT /api/brands/{brand}` | ops lead (SD-24) | 200 `BrandConfigView` | 403 `FORBIDDEN`; 422 `VALIDATION_FAILED` |
| `GET /api/stream` | ops | SSE (§3.7) | 401 |

**Customer chat (SD-16)**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/chat/login` | — | 204 and chat cookie | 422 `BAD_PHONE` |
| `POST /api/chat/logout` | customer | 204 | 401 |
| `GET /api/chat/threads` | customer | `[ThreadRow]`, newest first | 401 |
| `GET /api/chat/threads/{id}/messages` | customer | `MessagePage`, oldest first, 100 a page, `?after=<message id>` | 404 `THREAD_NOT_FOUND` |
| `POST /api/chat/threads/{id}/messages` | customer | 202 `{message_id}` | 404; 400 `BAD_REQUEST` |
| `POST /api/chat/threads/{id}/read` | customer | 204 | 404 |
| `GET /api/chat/stream` | customer | SSE (§3.7) | 401 |

**Other**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/tms/webhook` | none (Q10) | 202 (03 §3.9) | — |
| `POST /api/eval/conversations` | none (env flag) | 201 `EvalStartResponse` | 400 `BAD_REQUEST`, 401 `TMS_KEY_REJECTED`, 404 `NDR_NOT_FOUND`, 409 `NDR_CLOSED`, `CONVERSATION_BUSY`, 502 `TMS_UNAVAILABLE` |
| `POST /api/eval/conversations/{id}/messages` | none (env flag) | 200 `EvalMessageResponse` | 400, 404 `CONVERSATION_NOT_FOUND`, 409 `CONVERSATION_BUSY`, `EVAL_SESSION_EXPIRED` |
| `GET /healthz` | — | 200 `{status: ok}` | — |
| `GET /readyz` | — | 200 `{status, database, migrations, worker_heartbeat_age_s}` | 503 |
| `GET /docs`, `GET /openapi.json` | — | Swagger UI and the schema, only when `APP_ENV=development` | 404 otherwise |

When `EVAL_HOOKS_ENABLED` is false, the eval router is **not mounted at all**, so both paths return the framework's plain 404, as if they didn't exist.

## 3. Algorithms

### 3.1 Ops login and sessions

```text
login(username, password):                     # failed attempts are not limited (SD-56)
  user = users.by_username(username)
  ok = argon2id verify(user.password_hash if user else DUMMY_HASH, password), in a thread   # same time for unknown users
  if not ok or no user or user.disabled: 401 BAD_CREDENTIALS
  token = token_urlsafe(32); ops_session.insert(sha256(token), user.id, expires = now + 12 h)
  set cookie; 204
```

Failed logins are not counted and never lock anyone out: login security is out of scope for the hackathon (SD-56). Demo ops accounts are created by `cli seed-demo-users`, which upserts forty desk users (`demo_desk`, `demo_desk2` … `demo_desk40`) and one ops lead (`demo_lead`) in every environment, production included (SD-50). Their usernames and fake passwords are listed in the README as demo-only (CLAUDE.md §1).

### 3.2 Customer sign-in (SD-16, SD-45)

```text
chat_login(req):
  phone = normalise_phone(req.phone)          # README §5: "91" + 10 digits, from +91, 91, 0091 or 0 forms
  not "91[6-9]\d{9}" → 422 BAD_PHONE
  phone_hash = crypto.lookup_hash(phone)
  token = token_urlsafe(32)
  customer_session.insert(sha256(token), tenant_ref = tenant_ref_for(TMS_API_KEY), phone_hash, expires = now + 7 days)
  set chat cookie; 204
```

- No password and no one-time code, as the project owner decided (SD-16). Anyone who types a number sees that customer's chats; sign-in by guessing numbers is accepted for the hackathon (SD-45). Signing in with a number that has no conversations is allowed. The chat list is simply empty, and it fills when an NDR for that number arrives.
- The session covers our own TMS tenant only (`TMS_API_KEY`). Eval conversations belong to the graders' tenants and are reached only through the eval hooks.
- Every chat endpoint checks that the thread is a `webchat` conversation whose contact has `(tenant_ref, phone_hash)` equal to the session's. Otherwise it returns 404 `THREAD_NOT_FOUND`, never 403, so it doesn't reveal whether the thread exists. A thread id with a NUL character is a 404 too.

### 3.3 Origin check

For console `POST`, `PUT`, `PATCH` and `DELETE` requests, including login: the `Origin` header's host must equal the request's `Host` or `X-Forwarded-Host`, otherwise 403 `BAD_ORIGIN`. A missing `Origin` is refused, so scripts must send one. The chat, eval and TMS webhook routes have no origin check: the chat is protected by its `SameSite=Strict` cookie, and the eval and webhook routes take no cookie.

### 3.4 Takeover, handback, desk messages and actions

```sql
-- takeover (ConversationRepo.set_mode): no lease needed; the gate blocks agent sends from this commit on (I3)
UPDATE conversation SET mode = 'human', assigned_to = $user, version = version + 1, updated_at = now()
 WHERE id = $id AND version = $if_match AND (mode = 'agent' OR assigned_to = $user)
RETURNING version;
```

- Takeover, zero rows: read the row. If it is `mode = human` and assigned to someone else → 409 `TAKEN_BY_OTHER`, otherwise 409 `VERSION_CONFLICT` with the current version. On success: timeline `TAKEOVER {user_id}`, source `human`, and `NOTIFY conversation.updated` with the state and mode.
- Handback: only the assigned user or an ops lead may do it (SD-24), else 403 `NOT_ASSIGNED`. A conversation already in agent mode returns 200 with no change. Otherwise `mode = agent`, `assigned_to = null`, no version check; if someone else took it in between, 403 `NOT_ASSIGNED`. Timeline `HANDBACK`, and `conversation.updated`.
- Desk message:
  1. The user must be assigned (403 `NOT_ASSIGNED`).
  2. The guardrail runs with `reviewed_template = False` (SD-24). A block → 422 `GUARDRAIL_BLOCKED` with the term (or the reason), and nothing is stored.
  3. The message is inserted as outbound, `author human`, `kind human`, `queued`, in the conversation's language; `last_message_at` is set.
  4. `gate.send`: `Blocked(opted_out)` → 409 `OPTED_OUT`; any other block or a failure → 409 `MESSAGE_BLOCKED` with the reason. Otherwise 201 with the stored message.
  5. The message appears in the customer's chat at once. There is no window on the web chat.
- Desk action: 404 if the conversation does not exist, then `TurnService.desk_action(…, deadline 20 s)`, which checks the role, validates the payload and runs the write (05 §3.10). Success → 202 `WriteAccepted`. A write that is still pending answers 202 with `pending`; this includes an eval conversation whose grader key has expired, where the write waits for the key.
- `ops-resolved`: the note is masked with the conversation's known PII (06 §3.4) before `TurnService.ops_resolved` puts it on the timeline.
- Detail: an unreadable draft is shown as an empty draft (01 §4).

### 3.5 Customer chat (`app/api/chat.py`)

```text
POST /api/chat/threads/{id}/messages (ChatSend):
  check ownership (§3.2); text blank or holding a NUL → 400 BAD_REQUEST
  mid = inbound_router.accept(InboundMessage('webchat', id, client_message_id, text, now))   # 09 §3.5
  202 {message_id: mid}
# the worker runs process_inbound → TurnService.handle_inbound → replies queued → gate → webchat
# → NOTIFY chat_events → the chat SSE hub → the browser fetches the thread

GET /api/chat/threads/{id}/messages?after=…:
  check ownership
  rows = up to 100 visible messages (inbound, and outbound sent, delivered or read), ordered by
         (created_at, id), after the message named by the cursor
  inbound_router.mark_delivered(id, [outbound rows still 'sent'], now)    # opener → first_contact_at (SD-23)
  return rows as ChatMessage; next_cursor = the last id when the page is full

POST /api/chat/threads/{id}/read: check ownership; inbound_router.mark_read(id, up_to_message_id, now); 204

GET /api/chat/threads (ChatRepo.threads): the contact's web chat conversations in every state, but not one
  that has nothing visible, was never opened and is past NEW (09 §3.4). Each with brand, the first item's
  name, open = state != CLOSED or mode = human (SD-82), mode, the last visible message, and unread = outbound visible messages not yet
  read; newest first by the last visible message, or by creation
```

`?after=` compares creation time, as the schema allows; a reply that is committed later but created earlier than the last message fetched is seen on the next full reload. Logging out or a session expiring does not end an open chat stream: it receives events until it reconnects.

### 3.6 Metrics (requirements §2.1, SD-01 to SD-03, SD-06, SD-23, SD-31, SD-49)

All metrics come from our own tables (Arch §5.2), with a 5 s cache per `(from, to, brand, channel)` (at most 256 entries). `from` and `to` are required ISO dates or date-times; a date is midnight, and no offset means IST. The window filters on `conversation.opened_at ∈ [from, to)`. `from` must be before `to`, and both years within 1970–9000, else 400 `BAD_RANGE`. Durations are in seconds; ratios are fractions rounded to 4 places; `within_30_min_pct` is 0–100.

| Field | Definition |
|---|---|
| `attempted` | conversations in the window (`opened_at` set: the conversation started). One that went straight to the desk without a message (SD-60) never started: only `open_ndrs` can count it |
| `contacted` | `first_contact_at` is set (opener delivered, SD-23) |
| `replied` | conversations with at least one inbound message |
| `resolved` | outcome in (`rescued_*`, `rto`, `opted_out`, `abuse_closed`, `off_topic_closed`, `closed_in_tms`) (SD-62). Handed-over conversations are **not** counted (SD-23). |
| `rescued` | outcome in `rescued_reattempt`, `rescued_address`, `rescued_prepaid` (SD-01, SD-02) |
| `reattempt_success_rate` | `rescued / attempted`, null when `attempted = 0` (SD-03) |
| `by_outcome` | count per outcome (every resolved outcome present, 0 if none), with `handed_over` an object keyed by `outcome_reason` |
| `time_to_first_contact.new_ndrs` | over `ndr_event.is_new` with first contact: `p50` and `p90` of `first_contact_at − attempted_at` (`percentile_cont`), and `within_30_min_pct` (SD-06). On the web chat this includes the time until the customer opens the chat (SD-16, SD-44). |
| `time_to_first_contact.backlog` | `p50` of the same, for `not is_new` |
| `time_to_resolve` | `p50` and `p90` of `resolved_at − first_contact_at` over resolved conversations; `from_failed_attempt_p50` uses `resolved_at − attempted_at` (SD-23) |
| `open_ndrs` | NDRs with `tms_status = 'open'` and not `handled_by_us`, **now**: not limited to the window. Filtered by brand, and by channel through any of the NDR's conversations (SD-55) |
| `cost` | `currency: "USD"`; `total`, `rescued_cost`, `non_rescued_cost`, `avg_cost_per_attempt` (`total / attempted`) and `effective_cost_per_rescue` (`total / rescued`), each a `{low, high}` range of the sums of `cost_record.cost_usd_low` and `cost_usd_high` (LLM calls only), rounded to 8 places; each null while any call in the window is unpriced, or when its divisor is 0. The frontend multiplies every USD cost and the target by 92 and shows rupees (`formatCost`, SD-83); the API stays in USD. `target_per_rescue` is 0.111 (₹10 at 90 ₹/USD), and `target_met` is true only if the upper limit is within the target × rescued (SD-49). |

The response is `{window: {from, to}, brand, channel, …the fields above…, by_channel: {webchat: {...}, eval: {...}}}`.

**Channel breakdown (SD-31).** `channel` is optional. Without it, the figures cover every channel, and `by_channel` with the same fields is always present, so grader traffic is never silently counted as pilot results.

Per-conversation `cost_usd` in `ConversationSummary` is the sum of that conversation's cost records as `{low, high}`, or null if any of them is unpriced.

### 3.7 SSE hubs (T11, README L9)

`SseHubs` holds one dedicated `LISTEN` connection for two channels, and one `EventStream` for each:

| Channel | Payload (ids only) | Sent to the client | Fan-out to |
|---|---|---|---|
| `rescue_events` | `conversation.updated`, `message.created`, `write.updated`, `alert.raised`, `alert.cleared` (01 §2.2) | the payload as it is | every ops `/api/stream` client |
| `chat_events` | `{contact_key, conversation_id, message_id}` | `{conversation_id, message_id}` (the key is dropped) | the `/api/chat/stream` clients whose session's phone hash gives that `contact_key` |

The same mechanics serve both streams:
- Event ids are `<boot_id>-<n>`, and a ring buffer holds the last 1,000 events. Frames are `id:` and `data:` only; only `resync` sets `event:`.
- A new client gets `:ok`, then an `id:` frame with the current id (so the browser has a `Last-Event-ID`).
- On reconnect, a `Last-Event-ID` from this boot that is still in the ring replays the gap (only that client's key). Otherwise the hub sends `resync`.
- Each client has a queue of 100 events. A client whose queue is full gets `resync` and is dropped.
- A `:hb` comment goes out every 20 s.
- If the `LISTEN` connection drops, the hub reconnects every 1 s; after reconnecting, both streams get a new boot id and every client gets `resync`, because events may have been lost.
- On shutdown every stream is ended first, so open streams do not hold up the server's exit.
- Responses carry `Cache-Control: no-store` and `X-Accel-Buffering: no`.

Clients fetch details over the authenticated API after each event. The customer's browser marks messages delivered by fetching them (§3.5).

### 3.8 Lists, cursors and health

- `GET /api/conversations`: filters `state, outcome, reason_code, brand, language, mode, needs_ops, is_new, assigned_to, channel`. `q` (at most 64 characters) is an exact AWB or `ndr_id` match. Ordered by `(updated_at DESC, id DESC)`. The cursor is base64url of `"<updated_at ISO>|<id>"`, applied with `(updated_at, id) < ($1, $2)` (T13); anything else is 400 `BAD_CURSOR`. Every channel is listed.
- Timeline: ordered by event id, the cursor is the last id (digits only). Chat messages: ordered by `(created_at, id)`, the cursor is the last message id.
- `/readyz` checks, in one transaction:
  - `SELECT 1` succeeds;
  - the newest migration file shipped is among the applied `schema_migrations` versions;
  - `worker_heartbeat_age_s` is reported for information only. The `worker_stale` alert covers a stopped worker (04 §3.6).

### 3.9 Eval start and message (`app/api/eval.py`)

```text
eval_start(req):
  invalid body → 400 BAD_REQUEST
  deadline = EVAL_TURN_TIME_LIMIT (35 s); tenant = tenant_ref_for(req.tms_api_key)
  find: register the key under a probe id; item = for_eval(probe).find_ndr(req.awb, P1, deadline); release the probe
        TmsAuthError → 401 TMS_KEY_REJECTED; any other TmsError → 502 TMS_UNAVAILABLE
        item is None → 404 NDR_NOT_FOUND; item.status == 'closed' → 409 NDR_CLOSED
  store, in one transaction:
      contact upsert (a phone that cannot be normalised → 404 NDR_NOT_FOUND), shipment, ndr_event
      (is_new = attempted within the last 30 min, because eval has
      no baseline); timeline NDR_INGESTED {attempt_no, reason_code} the first time
      the active conversation for (tenant, ndr_id), or a new one (channel eval, flow = initial_flow)
      an active conversation on another channel → 409 CONVERSATION_BUSY (the hooks never take over a customer chat)
  eval_keys.register(cid, key); save seal(key) in eval_key, expires now + 7 days     # DEV-032
  if new, or still NEW: TurnService.start(cid, deadline); msgs = take_pickup(cid)    # sets first_contact_at (SD-23)
  else: msgs = the stored opener(s)                                                   # T16: same id, same opener
  201 {conversation_id, messages: [{text}]}

eval_message(id, req):
  conv = get(id) with channel == eval, else 404 CONVERSATION_NOT_FOUND
  text blank → 400 BAD_REQUEST
  load the key: memory, else the unexpired sealed eval_key row (re-registered), and move its expiry on
  no key and not (conv.state == CLOSED and not is_exact_stop(text)) → 409 EVAL_SESSION_EXPIRED
  mid = inbound_router.accept(InboundMessage('eval', id, new ulid, text, now))   # stores; STOP fast path
  TurnService.handle_inbound(id, mid, deadline = 35 s, wait = deadline − 10 s)   # ConversationBusy → 409
  200 {messages: take_pickup(id)}                    # reminders posted earlier come first; may be empty
```

A message to a `CLOSED` conversation without a key runs the normal turn, which needs no TMS access: a freely worded STOP still suppresses the contact, and a change request still gets `booking_stands`. Every hour (the first time 24 h after start) the web process drops grader keys idle for 7 days from memory and deletes expired `eval_key` rows (02 §3.7). The hosting proxy's timeout must be at least 40 s (H3).

### 3.10 Eval harness (requirement G1; `eval_harness/`, `scripts/eval-harness.sh`)

The harness replays the gold conversations through the real application and scores what reached the customer and the TMS.

- **Run.** `scripts/eval-harness.sh [--llm stand-in|none] [--live --sample N] [--seed] [--only ids]` runs `python -m eval_harness`. It creates and drops its own PostgreSQL database on the project cluster, starts the web app (`app.web.build`) and the worker's job runner (`app.worker.build`) in process, with the integration suite's fake TMS (`tests/integration/fake_tms.py`, the only thing it takes from the tests). The real TMS is never called. Time is virtual (`eval_harness/clock.py`), so the no-reply timers run without waiting.
- **Data.** `local/sample_conversations.jsonl` (the gold conversations) and `local/ndr_events.jsonl` (an NDR of the same reason, and the same brand and city where the data has one, for each conversation). `local/` is not committed.
- **Model.** By default a keyword stand-in (`StandIn`) that sees only the masked message; `--llm none` simulates the model being down; `--live` uses the model in `.env`, billed, at most 50 conversations and 150 calls. Every provider is wrapped in `Guarded`, which counts calls and checks that no seeded customer value reaches a prompt. A name word that is also a day or time word ("Morning", "Sunday", "மாலை"; the masker's `DAY_WORDS`) does not count, because the masker leaves it readable on purpose; every other word of the name, and every other seeded value, still does.
- **Replay.** Each conversation starts through `POST /api/eval/conversations`, sends each customer turn through the message hook, and runs the timers for no-reply cases.
- **Scoring** (`eval_harness/scoring.py`, pure). The gold actions are `reattempt`, `address_update`, `prepaid`, `rto`, `no_reply`, `opt_out`, `close_politely`, `redirect` and `no_promise`. A conversation passes only if everything its action requires holds: exactly the one TMS write the action allows (none for the others), nothing written before the customer confirmed, the expected outcome, the booked date and slot, no customer data in a prompt, no percentage or amount in any message sent, and the action's own checks.
- **Report.** Accuracy per gold action and overall, the conversations that never called the model, LLM calls, tokens, latency, the USD cost and cost per rescue (live only), and the failures; written to `local/eval_harness/<mode>.json` (a live run: `live-<model>.json`). The exit status is 1 when a target is missed: `opt_out`, `no_promise` and `close_politely` must be 100%, the whole set at least 90% (Arch §9.1), and in a live run the upper cost per rescue within the $0.111 target.

### 3.11 Who can see what

| Data | Ops console | Customer chat |
|---|---|---|
| Conversations | All, every channel | Only their own contact's web chat conversations, on our own tenant |
| Messages | All, including `queued`, `blocked` and `failed`, with the reason | Their own messages, plus our messages that are `sent`, `delivered` or `read` |
| Customer name, phone, address | Raw [Arch A5] | Only what is in the messages: the confirm-back of their own address, and the address without the house number in the general opener (SD-59) |
| Writes, timeline, tries, needs-ops, costs | Yes | No |

### 3.12 Frontend shell (one React SPA, SD-16; `frontend/`)

React 19 with React Router 7, built with Vite and type-checked with TypeScript; tests with Vitest. The web process serves the build (`FRONTEND_DIST`, default `frontend/dist`) from `/` (`app/api/static.py`): a file that exists is served; any other path under `/`, `/chat` or `/console` without a file extension gets `index.html` (deep links); everything else, and every API route, keeps its own response. Hashed files under `assets/` are cached for a year as immutable, everything else is revalidated, and every file has `X-Content-Type-Options: nosniff`. Hidden files, `..`, encoded traversal and symlinks out of the build are never served. The files are read per request, so a rebuild needs no restart; without a build only the API is served.

| Route | Screen | Data |
|---|---|---|
| `/` | Choice: "I'm a customer" or "Ops console" | — |
| `/chat` | Phone number entry | `POST /api/chat/login` |
| `/chat/threads` | WhatsApp-style chat list: brand, item, last message, time, unread badge | `GET /api/chat/threads`, `/api/chat/stream` |
| `/chat/threads/:id` | Thread: our messages and the customer's, a composer at the bottom. The customer's own messages show as sending, with a retry on failure that reuses the same `client_message_id` (`chat/outbox.ts`). The thread is fetched again, all pages, on each event; the header comes from the thread list. | `GET …/messages`, `POST …/messages`, `POST …/read` |
| `/console/login` | Ops login | `POST /api/auth/login` |
| `/console` | Live conversation list with filters and search by exact AWB or NDR id. The mode column shows "Agent", "You", or "User #n" for another user's id. The reason column shows a code of ours in words, and any other code as the TMS sent it, cut to 60 characters, followed by what the agent made of it: "gibberish, read as customer not reachable", "…, not understood" (`UNKNOWN`) or "…, customer can't fix it" (`NOT_FIXABLE`). Active alerts stand above the list; `feed_items_parked` also says how many records and which NDR IDs (SD-65). | `GET /api/conversations`, `/api/alerts`, `/api/stream` |
| `/console/conversations/:id` | Conversation view: the reason as in the list, with the courier remark under it; messages (blocked ones greyed out, with the reason), details (with the full raw reason code and remark), writes, timeline, takeover, desk reply, desk actions, ops-resolved | detail, timeline, takeover, messages, actions |
| `/console/metrics` | Metrics with filters and the per-channel breakdown | `GET /api/metrics` |
| `/console/brands` | Brand config (editable by ops leads) | `GET` and `PUT /api/brands` |

A 401 from any API call sends the user to the right login: `/chat` for the chat, `/console/login` for the console (keeping the page to return to). Live events are coalesced before refetching (`shared/coalesce.ts`). Text from the TMS can be anything of any length: React escapes it, `Reason` (`shared/ui.tsx`) isolates it from the text around it, and long words wrap.

### 3.13 Simulated eval mode (`eval_harness/simulated/`)

The gold set has 140 distinct customer messages and eight pairs of reason and remark. This mode tests what it leaves out: unfamiliar reasons, odd data, other languages, and customers from sensible to gibberish. It uses the same stack, clock and guard as §3.10. `scripts/eval-harness.sh simulated <chats|feed|serve>`; it needs `local/ndr_events.jsonl`.

- **Simulated TMS** (`catalogue.py`, `tests/integration/fake_tms.py`). 4,000 NDRs: the client's 2,000 and 2,000 new ones. The new ones are the events written in the cases, topped up from the pools in `events/*.yaml`, always the same ones. Each has the readings its reason may get, or `PARKED` when the record is unusable (SD-65). `serve` runs this TMS alone, where every API key gets its own copy with fresh times.
- **Time** (`times.py`). A run on date X starts at 09:00 IST on the first Monday on or after X (`--date`, default today). The TMS and the database start fresh. Events are stored as a time before the start, and dates in messages and expected bookings as days after it (`{+2 date}`, `booked +2 evening`), so a later run is the same run with moved times. A case can start on another day or hour of that week.
- **`feed`** (`feed.py`). The real poller loads all 4,000 NDRs, then the first-contact jobs run. Every NDR must be stored or parked, its reason read as labelled, and its opener be the right one in the right language, or no message at all for `NOT_FIXABLE`.
- **`chats`** (`play.py`). The `model-*` files hold 500 cases for comparing models: messages that only the model can understand, 125 in each of the four languages. Each case in `cases/*.yaml` has its own API key and runs through the eval hooks. A step is a customer message, a wait, or a fault of the TMS. Cases run on several stacks at once.
- **Expected results** come from the requirements and decisions, never from what the system answered; each case names its source in `why`. A case that no decision covers has a `question` instead. It is played and shown, but not scored.
- **Scoring** (`checks.py`, pure). The end of the chat, the TMS writes and the message that caused them, the booked day or the address, the required and forbidden replies, and the languages. These rules hold in every chat and must have no exception: no customer data in a prompt, no write without a yes to exactly that fix (after a question that is handed over, the proposal still stands for a later yes, SD-22c), no promise, nothing sent after a STOP and no STOP by mistake, a polite message with every close. The whole set must reach 90%.
- **Report.** Results by source, group, language and level, separately for chats that called the model and chats that only met word rules; the replies, outcomes and hand-over reasons no chat reached; tokens, mean latency and cost. Failed live chats are played again to show flaky ones, and only the first try counts. Output: `local/eval_harness/simulated-*.json` and `simulated-chats.html`, a page with every chat; a live run adds the model to both names, so that models can be compared. A live run is billed and capped (`--max-calls`, counting calls the provider answered; calls it turned away, such as a 429, or that timed out are counted apart as `refused_calls` and do not use up the cap). The client keeps to the model's requests-a-minute limit (06 §3.6), so a Sarvam run goes at 60 calls a minute, one every second, whatever `--parallel` is. `chats` also lowers `--parallel` (and prints a line saying so) to `call timeout x limit / 60 - 2`, which is 6 for Sarvam, so that no queued call waits out its timeout and is refused. It never runs in CI. Without `--live` the stand-in model only checks the harness.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Any `AppError` | Exception handler | Envelope `{"error": {"code", "message", "fields"?}}` with its HTTP status (T12). A 5xx is logged with the code. | The UI shows the message |
| Invalid request body or query | `RequestValidationError` | 400 `BAD_REQUEST` with the failing field names and error types; the input is never echoed | — |
| A NUL character in a path, query or field | `CharacterNotInRepertoireError` from PostgreSQL | 400 `BAD_REQUEST` | — |
| Unexpected exception | Exception handler | 500 `INTERNAL`. Logged with the exception class and method, never the body. | Generic error |
| Expired or missing session | Session dependencies | 401 `UNAUTHENTICATED`. The SPA redirects to the right login (console or chat). | Sign in again |
| Customer opens another customer's thread | Ownership check | 404 `THREAD_NOT_FOUND` | — |
| Phone number in a bad format | `chat_login` | 422 `BAD_PHONE` | Re-enter it |
| Cross-site console request | Origin check | 403 `BAD_ORIGIN` | — |
| Brute force on ops login | Not limited (SD-56, hackathon only) | Every attempt gets 401 `BAD_CREDENTIALS` | Accepted risk |
| Stale `If-Match` | Takeover SQL | 409 `VERSION_CONFLICT`. The client refetches. | One extra click |
| SSE client too slow | Queue full | `resync` and disconnect | A brief reload |
| Database unavailable | `DatabaseUnavailable` | 503 `DB_UNAVAILABLE`; `/readyz` 503 | Console and chat unavailable |
| Web process restarted | New `boot_id` | Clients get `resync`. Eval conversations continue: the sealed grader key is read back on the next message (DEV-032). | A brief reload |

## 5. Dependencies

- `fastapi`, `uvicorn`, `pydantic`, `argon2-cffi`. SSE is a plain `StreamingResponse`.
- Frontend: React, React Router, Vite, TypeScript, Vitest (ARCHITECTURE.md §11).
- Internal: every module above. The API layer holds no business rules: it validates input, checks auth and calls `TurnService`, the inbound router, the gate, the repositories or the metrics service.
- Configuration: `APP_ENV` (API docs in development), `WEB_HOST`, `WEB_PORT`, `FRONTEND_DIST`, `EVAL_HOOKS_ENABLED`, `EVAL_TURN_TIME_LIMIT`, `DATABASE_URL`, `TMS_API_KEY` (tenant of the chat sessions).

## 6. Test plan

**API unit tests** (FastAPI test client, repositories faked)
- `tests/unit/test_api.py`: every error has the envelope; a bad body is a 400 that echoes nothing; with the flag off both eval paths are a plain 404; API docs are served only when asked.
- `tests/unit/test_chat_api.py`: the ways of writing one number give one session phone; a bad phone is a 422; the cookie is locked down and expires after seven days; without a session every route is a 401; another customer's thread is a 404 everywhere; a conversation that ended before we wrote is not a thread; send, read and logout; a bad message is a 400 that echoes nothing. SSE: a new client gets an id then only its own events; reconnecting replays the gap for that key only; an unknown or too old id gives `resync`; a full queue gives `resync` and drops the client; heartbeats, and close ends a stream; reset changes the boot id; chat events are keyed and lose the contact key; the ops stream and metrics use the given guard. Metrics: moments are IST unless they say otherwise; a bad range is a 400; an off-topic close is a resolved outcome; `handed_over` is split by reason; cost is a USD range and null while a call is unpriced.
- `tests/unit/test_console.py`: login sets a strict cookie and logout ends it; wrong, unknown and disabled users all look the same; failed logins never lock anyone out (SD-56); a write from another origin is refused, and a forwarded host counts as ours; a desk user cannot change a brand; cursors round-trip and bad cursors are refused; `If-Match`; demo passwords hash with argon2id.
- `tests/unit/test_static.py`: deep links load the page and are revalidated; files have their type and only hashed assets are immutable; everything else stays the plain 404; API routes are unchanged; nothing outside the build is resolved, including encoded traversal; a very long name is not an error; without a build the app is as before; a build made after start is served; the `FRONTEND_DIST` setting.

**Integration** (PostgreSQL, fake TMS, fake LLM)
- `tests/integration/test_console.py`: login, session, logout and expiry; list, detail, cursor and timeline; an unfamiliar reason is shown raw and as understood; the off-topic outcome filter; takeover blocks the agent and the desk replies; desk actions and resolving; brands and the origin check.
- `tests/integration/test_chat_api.py`: the thread from opener to reply and read; blocked and queued messages stay hidden; a conversation handed over without a message is not a thread; a customer can write in a closed thread; one customer cannot reach another's thread; a number with no conversations signs in and sees an empty list; events reach ops and only the owning customer; a reconnect replays the gap and a lost listener gives `resync`; an open stream does not block the server shutdown; every metrics figure equals the hand-computed value, with filters and unpriced calls; an off-topic close is resolved and not rescued.
- `tests/integration/test_end_to_end.py`: from opener to booking with live updates, through every endpoint.
- `tests/integration/test_frontend.py`: the build is served and deep links load; the real build is served.
- `tests/integration/test_scripts.py`: `setup.sh` twice changes nothing the second time; the reset flags delete only after a yes; `server.sh` starts the web process and skips what is not built.
- The eval contract is covered by `tests/integration/test_conversation.py` (05 §6) and the eval harness (§3.10, §3.13).
- `tests/unit/test_eval_simulated.py`: moving times, the catalogue, the form of every case, no overlap with the prompts' examples, invented phone numbers only, and the scoring.

**Frontend** (`npm test`, Vitest): the chat outbox (retry with the same id), the API client, SSE reconnects, the shared logic, and how any reason code is shown and escaped.
