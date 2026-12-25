# LLD 10: HTTP API and frontend shell

Covers the ops console, the customer web chat, auth, the eval hooks, SSE, metrics and health. Implements HLD §4.1 (eval hooks), §4.4 (console API), §4.5 (SSE), §4.6 (health), §3.7 (takeover and desk actions), §3.8 (live updates and metrics) and requirement M5. Decisions applied: SD-01 to SD-03 and SD-23 (metric definitions), SD-16 (web chat, sign-in by phone number only), SD-24 (desk rights), SD-31 (eval conversations in the metrics).

All routes are FastAPI routers in `app/api/`. The web process runs **one** uvicorn worker (T18), because a grader key's rate limit is counted in that process's memory. The same process serves the one React frontend (§3.11), which holds both the ops console and the customer chat (SD-16).

## 1. Data structures

### 1.1 Auth

```python
class OpsUser(BaseModel, frozen=True): id: int; username: str; role: Literal["desk", "ops_lead"]
class Customer(BaseModel, frozen=True): tenant_ref: str; phone_hash: bytes; contact_key: str
class LoginRequest(BaseModel):  username: str = Field(max_length=64); password: SecretStr = Field(max_length=256)
class ChatLoginRequest(BaseModel): phone: str = Field(max_length=20)

OPS_COOKIE  = "ndr_session"   # HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=43200
CHAT_COOKIE = "ndr_chat"      # same flags; Max-Age=604800 (7 days) [LLD]
```

Both cookies hold 32 random bytes in base64url. The database stores only `sha256(token)`: ops sessions in `ops_session`, customer sessions in `customer_session` (01 §1.1, README L5). A customer session has no password behind it, by the project owner's decision (SD-16).

### 1.2 Response models (HLD §4.4 schemas)

```python
class ConversationSummary(BaseModel):
    id: str; ndr_id: str; awb: str; brand: str; reason_code: ReasonCode; channel: ChannelName
    language: Language | None; state: State; mode: Mode; assigned_to: str | None
    outcome: Outcome | None; needs_ops: bool; needs_ops_reason: str | None
    is_new: bool; deadline_at: datetime; first_contact_at: datetime | None; last_message_at: datetime | None
    cost_usd: CostRange | None; version: int; updated_at: datetime

class ConversationDetail(ConversationSummary):
    customer: CustomerView        # {name, phone, preferred_language, opted_out}: raw, console only [Arch A5]
    ndr: NdrView                  # attempt_no, attempted_at, courier_remark, payment_mode, cod_amount, address, items
    messages: list[MessageView]; writes: list[WriteActionView]
    pending_details: DraftView; tries: dict[str, int]; stop_plan: StopPlan | None

class MessageView(BaseModel):
    id: str; direction: Literal["in","out"]; author: Literal["customer","agent","human","system"]
    text: str | None; language: Language | None
    kind: Literal["opener","reply","reminder","stop_confirm","handover","human","inbound"]
    delivery: str; block_reason: str | None; at: datetime

class WriteActionView(BaseModel):
    id: str; action: Action; payload: dict; status: WriteStatus; reject_code: str | None
    attempts: int; replayed: bool; source: Literal["agent","human"]; created_at: datetime; settled_at: datetime | None

class TimelineEventView(BaseModel): id: int; awb: str; type: str; source: str; at: datetime; details: dict
class Page(BaseModel, Generic[T]): items: list[T]; next_cursor: str | None
class Metrics(BaseModel): ...      # the HLD §4.4 shape, plus by_channel (SD-31)
class BrandConfigView(BrandConfig): updated_at: datetime; updated_by: str | None

# customer chat
class ChatThread(BaseModel):
    id: str; brand: str; item: str; open: bool; last_text: str | None; last_at: datetime | None; unread: int
class ChatMessage(BaseModel):
    id: str; mine: bool; text: str; at: datetime     # mine: written by the customer
```

### 1.3 Request models

```python
class DeskMessage(BaseModel): text: str = Field(min_length=1, max_length=1000)
class DeskActionRequest(BaseModel):
    action: Literal["reattempt","address","prepaid","rto","opt_out"]
    payload: dict      # per action: {date, slot} | {line1, landmark, city?, pincode} | {} | {reason?} | {}
class OpsResolvedRequest(BaseModel): note: str = Field(max_length=500)
class BrandPatch(BaseModel): tone: str | None; languages: list[Language] | None
                             allowed_actions: list[str] | None; ops_contact: str | None
class ChatSend(BaseModel): client_message_id: UUID; text: str = Field(min_length=1, max_length=2000)
class ChatRead(BaseModel): up_to_message_id: str
class EvalStartRequest(BaseModel): awb: str = Field(min_length=1, max_length=40); tms_api_key: SecretStr
class EvalStartResponse(BaseModel): conversation_id: str; messages: list[EvalText]
class EvalMessageRequest(BaseModel): text: str = Field(max_length=2000)
class EvalMessageResponse(BaseModel): messages: list[EvalText]
class EvalText(BaseModel): text: str
```

The eval bodies are exactly as the hackathon fixes them (Req §10.2). FastAPI's automatic 422 is replaced by a 400 `BAD_REQUEST` in the TMS-style envelope (T12).

## 2. Method signatures: endpoints

`ops` means a valid ops session. `assigned` means `mode = human` and `assigned_to = user`. `customer` means a valid chat session whose phone matches the conversation's contact.

**Ops console**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/auth/login` | — | 204 and cookie | 401 `BAD_CREDENTIALS`, 429 `TOO_MANY_ATTEMPTS` |
| `POST /api/auth/logout` | ops | 204 | — |
| `GET /api/auth/me` | ops | `OpsUser` | 401 `UNAUTHENTICATED` |
| `GET /api/conversations` | ops | `Page[ConversationSummary]` (filters §3.8) | 400 `BAD_CURSOR` |
| `GET /api/conversations/{id}` | ops | `ConversationDetail` | 404 |
| `GET /api/shipments/{awb}/timeline` | ops | `Page[TimelineEventView]` | 404 |
| `POST /api/conversations/{id}/takeover` | ops, `If-Match` | 200 `{mode, assigned_to, version}` | 409 `TAKEN_BY_OTHER`, `VERSION_CONFLICT`; 428 `IF_MATCH_REQUIRED` |
| `POST /api/conversations/{id}/handback` | assigned, or ops lead (SD-24) | 200 | 403 `NOT_ASSIGNED` |
| `POST /api/conversations/{id}/messages` | assigned | 201 `MessageView` | 403 `NOT_ASSIGNED`; 409 `OPTED_OUT`; 422 `GUARDRAIL_BLOCKED` (with `term`) |
| `POST /api/conversations/{id}/actions` | assigned, or ops lead | 202 `{write_id, status}` | 422 `VALIDATION_FAILED`; 409 `LEDGER_REFUSED` (`ALREADY_BOOKED`, `AFTER_RTO`, `DUPLICATE`), `CONVERSATION_BUSY` |
| `POST /api/conversations/{id}/ops-resolved` | ops | 200 | 404 |
| `GET /api/metrics` | ops | `Metrics` (`from, to, brand?, channel?`) | 400 `BAD_RANGE` |
| `GET /api/alerts` | ops | `[{kind, since, detail}]` | — |
| `GET /api/brands` | ops | `[BrandConfigView]` | — |
| `PUT /api/brands/{brand}` | ops lead (SD-24, D4) | 200 `BrandConfigView` | 403 `FORBIDDEN`; 422 `VALIDATION_FAILED` |
| `GET /api/stream` | ops | SSE (§3.7) | 401 |

**Customer chat (SD-16)**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/chat/login` | — | 204 and chat cookie | 422 `BAD_PHONE` |
| `POST /api/chat/logout` | customer | 204 | — |
| `GET /api/chat/threads` | customer | `[ChatThread]`, newest first | — |
| `GET /api/chat/threads/{id}/messages` | customer | `Page[ChatMessage]`, oldest first, `?after=<message id>` | 404 `THREAD_NOT_FOUND` |
| `POST /api/chat/threads/{id}/messages` | customer | 202 `{message_id}` | 404; 400 `BAD_REQUEST` |
| `POST /api/chat/threads/{id}/read` | customer | 204 | 404 |
| `GET /api/chat/stream` | customer | SSE (§3.7) | 401 |

**Other**

| Method and path | Auth | Success | Errors |
|---|---|---|---|
| `POST /api/tms/webhook` | — (Q10) | 202 (03 §3.9) | — |
| `POST /api/eval/conversations` | — (env flag) | 201 `EvalStartResponse` | 400 `BAD_REQUEST`, 401 `TMS_KEY_REJECTED`, 404 `NDR_NOT_FOUND`, 409 `NDR_CLOSED`, 502 `TMS_UNAVAILABLE` |
| `POST /api/eval/conversations/{id}/messages` | — (env flag) | 200 `EvalMessageResponse` | 400, 404 `CONVERSATION_NOT_FOUND`, 409 `CONVERSATION_BUSY`, `EVAL_SESSION_EXPIRED` |
| `GET /healthz` | — | 200 | — |
| `GET /readyz` | — | 200 `{db, migrations, worker_heartbeat_age_s}` | 503 |

When `EVAL_HOOKS_ENABLED` is false, the eval router is **not mounted at all**, so both paths return the framework's plain 404, as if they didn't exist (HLD §4.1).

## 3. Algorithms

### 3.1 Ops login and sessions

```text
login(req):
  key = (lower(username), client ip); if 5 failures in 15 min for key: 429                     [Prop]
  user = users.by_username(lower(username))
  ok = argon2.verify(user.password_hash if user else DUMMY_HASH, password)   # same timing for unknown users
  if not ok or user.disabled: record failure; 401 BAD_CREDENTIALS
  token = token_urlsafe(32); ops_session.insert(sha256(token), user.id, expires = now + 12 h)
  set cookie; 204
```

The failure counter is in process memory, which is fine with one web process (T18). Demo ops accounts are created by `cli seed-demo-users`, which creates five desk users and one ops lead in every environment, production included (SD-50). Their usernames and fake passwords are listed in the README as demo-only (CLAUDE.md §1).

### 3.2 Customer sign-in (SD-16)

```text
chat_login(req):
  digits = only the digits of req.phone; drop a leading '91' if 12 digits, or a leading '0' if 11
  if not re.fullmatch(r"[6-9]\d{9}", digits): 422 BAD_PHONE
  phone_hash = crypto.lookup_hash("91" + digits)
  token = token_urlsafe(32)
  customer_session.insert(sha256(token), tenant_ref = our own tenant, phone_hash, expires = now + 7 days)
  set chat cookie; 204
```

- No password and no one-time code, as the project owner decided (SD-16). Signing in with a number that has no conversations is allowed. The chat list is simply empty, and it fills when an NDR for that number arrives.
- The session covers our own TMS tenant only (`TMS_API_KEY`). Eval conversations belong to the graders' tenants and are reached only through the eval hooks.
- Every chat endpoint checks that the thread's contact has `(tenant_ref, phone_hash)` equal to the session's. Otherwise it returns 404 `THREAD_NOT_FOUND`, never 403, so it doesn't reveal whether the thread exists.

### 3.3 Origin check

For console `POST`, `PUT` and `DELETE` requests: the `Origin` header's host must equal the request's `Host` (or `X-Forwarded-Host`), otherwise 403 `BAD_ORIGIN`. The chat, eval and TMS webhook routes are exempt [LLD]. With `SameSite=Strict` cookies this is enough for the console, and needs no new environment variable.

### 3.4 Takeover, handback, desk messages and actions (HLD §3.7)

```sql
-- takeover: no lease needed; the gate blocks agent sends from this commit on (I3)
UPDATE conversation SET mode = 'human', assigned_to = $user, version = version + 1, updated_at = now()
 WHERE id = $id AND version = $if_match AND (mode = 'agent' OR assigned_to = $user)
RETURNING version;
```

- Takeover, zero rows: read the row. If it is `mode = human` and assigned to someone else → 409 `TAKEN_BY_OTHER`, otherwise 409 `VERSION_CONFLICT`. On success: timeline `TAKEOVER` and `NOTIFY conversation.updated`.
- Handback: sets `mode = agent` and `assigned_to = null`. Only the assigned user or an ops lead may do it (SD-24). Timeline `HANDBACK`.
- Desk message:
  1. The guardrail runs with `reviewed_template = False` (SD-24). A block → 422 `GUARDRAIL_BLOCKED` with the term.
  2. The message is inserted as outbound, `author human`, `kind human`, `queued`.
  3. `gate.send`: `Blocked(opted_out)` → 409 `OPTED_OUT`. Otherwise 201.
  4. The message appears in the customer's chat at once. There is no window on the web chat.
- Desk action: validate the payload per action, then `TurnService.desk_action(…, deadline 20 s)` (05 §3.10). `Refused` → 409 `LEDGER_REFUSED` with the reason. `LeaseBusy` → 409 `CONVERSATION_BUSY`. Success → 202 `{write_id, status}`.
- `ops-resolved` calls `TurnService.ops_resolved`. The note is masked with the conversation's known PII before it goes on the timeline.

### 3.5 Customer chat turn

```text
POST /api/chat/threads/{id}/messages (ChatSend):
  check ownership (§3.2)
  mid = inbound_router.accept(InboundMessage(channel 'webchat', id, client_message_id, text, now))   # 09 §3.5
  202 {message_id: mid}
# the worker runs process_inbound → TurnService.handle_inbound → replies queued → gate → webchat send
# → NOTIFY chat_events → the chat SSE hub → the browser fetches the new messages

GET /api/chat/threads/{id}/messages?after=…:
  check ownership
  rows = inbound messages, and outbound messages with delivery in (sent, delivered, read), after the cursor
  inbound_router.mark_delivered(id, [outbound ids in rows], now)     # opener → first_contact_at (SD-23)
  return rows as ChatMessage

POST /api/chat/threads/{id}/read: inbound_router.mark_read(id, up_to_message_id, now); 204

GET /api/chat/threads: the contact's conversations (all states), each with brand, the first item's name,
  open = state != CLOSED, the last visible message, and unread = outbound visible messages not yet read
```

### 3.6 Metrics (requirements §2.1, SD-01 to SD-03, SD-23, SD-31)

All metrics come from our own tables (Arch §5.2), with a 5 s cache per `(from, to, brand, channel)`. The window filters on `conversation.opened_at ∈ [from, to)`.

| Field | SQL definition |
|---|---|
| `attempted` | `count(*)` where `opened_at` is not null (the conversation started) |
| `contacted` | `count(*)` where `first_contact_at` is not null (opener delivered, SD-23) |
| `replied` | conversations with at least one inbound message |
| `resolved` | outcome in (`rescued_*`, `rto`, `opted_out`, `abuse_closed`, `closed_in_tms`). Handed-over conversations are **not** counted (SD-23). |
| `rescued` | outcome in `rescued_reattempt`, `rescued_address`, `rescued_prepaid` (SD-01, SD-02) |
| `reattempt_success_rate` | `rescued / attempted`, null when `attempted = 0` (SD-03) |
| `by_outcome` | `count(*)` grouped by outcome, with `handed_over` split by `outcome_reason` |
| `time_to_first_contact.new_ndrs` | over `ndr_event.is_new`: p50 and p90 of `first_contact_at − attempted_at` (`percentile_cont`), and the share within 30 min (SD-06). On the web chat this includes the time until the customer opens the chat (SD-16). |
| `time_to_first_contact.backlog` | p50 of the same, for `not is_new` |
| `time_to_resolve` | p50 and p90 of `resolved_at − first_contact_at` over resolved conversations; `from_failed_attempt_p50` uses `resolved_at − attempted_at` (SD-23) |
| `cost` | US dollars, each figure a `{low, high}` range: sums of `cost_record.cost_usd_low` and `cost_usd_high` (LLM calls only), split into rescued and not rescued; null while any call in it is unpriced. `avg_cost_per_attempt = total / attempted`. `effective_cost_per_rescue = total / rescued`, null when `rescued = 0`. `target_per_rescue` is 0.111, and `target_met` compares the upper limit with it (SD-49). |

**Channel breakdown (SD-31, decided).** `channel` is optional. Without it, the figures cover every channel, and the response always adds `by_channel: {webchat: {...}, eval: {...}}` with the same fields, so grader traffic is never silently counted as pilot results.

Per-conversation `cost_usd` in `ConversationSummary` is the sum of that conversation's cost records as `{low, high}`, or null if any of them is unpriced.

### 3.7 SSE hubs (HLD §3.8, §4.5, README L9)

The web process holds one dedicated `LISTEN` connection for two channels:

| Channel | Payload (ids only) | Fan-out to |
|---|---|---|
| `rescue_events` | `conversation.updated`, `message.created`, `write.updated`, `alert.*` | every ops `/api/stream` client |
| `chat_events` | `{contact_key, conversation_id, message_id}` | the `/api/chat/stream` clients whose session's contact has that `contact_key` |

The same mechanics serve both hubs:
- Event ids are `<boot_id>-<n>` and a ring buffer holds the last 1,000 events.
- On reconnect, a `Last-Event-ID` from this boot that is still in the ring replays the gap. Otherwise the hub sends `resync`.
- Each client has a queue of 100 events. A client whose queue is full gets `resync` and is dropped.
- A `:hb` comment goes out every 20 s.

Clients fetch details over the authenticated API after each event. The customer's browser marks messages delivered by fetching them (§3.5).

### 3.8 Lists, cursors and health

- `GET /api/conversations`: filters `state, outcome, reason_code, brand, language, mode, needs_ops, is_new, assigned_to, channel`. `q` is an exact AWB or `ndr_id` match. Ordered by `(updated_at DESC, id DESC)`. The cursor is base64url of `"<updated_at ISO>|<id>"`, applied with `(updated_at, id) < ($1, $2)` (T13).
- Timeline and chat messages: ordered by `id` (ULIDs sort by time), with the last `id` as the cursor.
- `/readyz` checks:
  - `SELECT 1` succeeds;
  - the newest `schema_migrations.version` equals the newest migration file shipped;
  - `worker_heartbeat_age_s` is reported for information only. The `worker_stale` alert covers a stopped worker (04 §3.6).

### 3.9 Eval start and message (HLD §3.3, §4.1)

```text
eval_start(req):
  invalid body → 400 BAD_REQUEST
  deadline = 35 s; tenant = tenant_ref_for(req.tms_api_key)
  tms = TmsClient(eval KeyRef, the memory bucket shared by that key)
  try item = tms.find_ndr(req.awb, P1, deadline)
  except TmsAuthError → 401 TMS_KEY_REJECTED;  TmsUnavailable | TmsDeadline → 502 TMS_UNAVAILABLE
  item is None → 404 NDR_NOT_FOUND;  item.status == 'closed' → 409 NDR_CLOSED   # the item's own status [Obs n=1]
  tx: upsert shipment, contact, ndr_event (is_new = attempted_at within the last 30 min [LLD]; eval has no baseline)
      existing = active conversation for (tenant, ndr_id)
      if existing: eval_keys.register(existing.id, key)       # and save it, sealed
                   return 201 {existing.id, [stored opener text]}          # T16, H2
      create conversation (channel eval, flow = initial_flow)
  eval_keys.register(cid, key);  save seal(key), expires now + 7 days
  TurnService.start(cid, deadline)
  msgs = take_awaiting_pickup(cid)                  # marks delivered; sets first_contact_at (SD-23)
  201 {cid, msgs}

eval_message(id, req):
  conv = get(id) with channel == eval, else 404 CONVERSATION_NOT_FOUND
  text blank → 400 BAD_REQUEST
  load the stored key into eval_keys if it is not in memory
  if eval_keys.get(id) is None and not (conv.state == CLOSED and not is_exact_stop(text)):
      409 EVAL_SESSION_EXPIRED
  mid = inbound_router.accept(InboundMessage('eval', id, new uuid, text, now))   # stores; STOP fast path
  try TurnService.handle_inbound(id, mid, deadline = 35 s)
  except ConversationBusy → 409 CONVERSATION_BUSY
  200 {messages: take_awaiting_pickup(id)}           # reminders posted earlier come first (H1)
```

The hosting proxy's timeout must be at least 40 s (H3).

### 3.10 Who can see what

| Data | Ops console | Customer chat |
|---|---|---|
| Conversations | All, every channel | Only their own contact's, on our own tenant |
| Messages | All, including `queued` and `blocked`, with the block reason | Their own messages, plus our messages that are `sent`, `delivered` or `read` |
| Customer name, phone, address | Raw [Arch A5] | Only what is in the messages, such as the confirm-back of their own address |
| Writes, timeline, tries, needs-ops | Yes | No |

### 3.11 Frontend shell (one React SPA, SD-16)

The SPA is built with Vite and served by the web process from `/`. It has two areas that share one build and one API client:

| Route | Screen | Data |
|---|---|---|
| `/` | Choice: "I'm a customer" or "Ops console" | — |
| `/chat` | Phone number entry | `POST /api/chat/login` |
| `/chat/threads` | WhatsApp-style chat list: brand avatar, item, last message, time, unread badge | `GET /api/chat/threads`, `/api/chat/stream` |
| `/chat/threads/:id` | Thread: our messages on the left, the customer's on the right, a composer at the bottom. The customer's own messages are disabled while sending, with a retry on failure using the same `client_message_id`. | `GET …/messages`, `POST …/messages`, `POST …/read` |
| `/console/login` | Ops login | `POST /api/auth/login` |
| `/console` | Live conversation list with filters and AWB search | `GET /api/conversations`, `/api/stream` |
| `/console/conversations/:id` | Conversation view: messages (blocked ones greyed out, with the reason), writes, timeline, takeover, desk reply, desk actions | detail, timeline, takeover, messages, actions |
| `/console/metrics` | Metrics with filters and the per-channel breakdown | `GET /api/metrics` |
| `/console/brands` | Brand config (editable by ops leads) | `GET` and `PUT /api/brands` |

Component internals and styling are left to the build.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Any `AppError` | Exception handler | Envelope `{"error": {"code", "message", "fields"?}}` with its HTTP status (T12) | The UI shows the message |
| Unexpected exception | Exception handler | 500 `INTERNAL`. Logged with `request_id` and the exception class, never the body. | Generic error |
| Expired or missing session | Session dependencies | 401. The SPA redirects to the right login (console or chat). | Sign in again |
| Customer opens another customer's thread | Ownership check | 404 `THREAD_NOT_FOUND` | — |
| Phone number in a bad format | `chat_login` | 422 `BAD_PHONE` | Re-enter it |
| Cross-site console request | Origin check | 403 `BAD_ORIGIN` | — |
| Brute force on ops login | Failure counter | 429 `TOO_MANY_ATTEMPTS` for 15 min | — |
| Stale `If-Match` | Takeover SQL | 409 `VERSION_CONFLICT`. The client refetches. | One extra click |
| SSE client too slow | Queue full | `resync` and disconnect | A brief reload |
| Web process restarted | New `boot_id` | Clients get `resync`. Eval conversations caught mid-turn lose their key (`EVAL_SESSION_EXPIRED`) [Arch §8]. | Grader restarts the conversation |

## 5. Dependencies

- `fastapi`, `uvicorn`, `pydantic`, `argon2-cffi`, `sse-starlette` (or a plain `StreamingResponse`).
- Frontend: React and Vite (ARCHITECTURE.md §11).
- Internal: every module above. The API layer holds no business rules: it validates input, checks auth and calls `TurnService`, the inbound router, the gate, the repositories or the metrics service.
- Configuration: `APP_ENV`, `EVAL_HOOKS_ENABLED`, `EVAL_TURN_TIME_LIMIT`, `DATABASE_URL`, `TMS_API_KEY` (tenant of the chat sessions).

## 6. Test plan

**API unit tests** (FastAPI `TestClient`, repositories faked)
- Every error code in §2 is reachable and has the envelope shape.
- With `EVAL_HOOKS_ENABLED=false`, both eval paths give a plain 404, the same as an unknown path.
- Chat login: `9876543210`, `+91 98765 43210` and `09876543210` give the same session phone; `12345` → 422.
- Ownership: customer A can't list, read, post to or mark read customer B's thread (404 every time).
- Roles: a desk user can't `PUT /api/brands/x` or hand back another user's conversation; an ops lead can.
- Ops login: the 6th failure → 429; a logged-out token is rejected.

**Integration** (PostgreSQL, fake TMS, fake LLM, worker running)
- End to end on the web chat:
  1. An NDR is ingested and the opener is posted.
  2. The customer signs in with that phone and sees one thread with the opener.
  3. Fetching sets `first_contact_at`.
  4. The customer sends "parso subah"; the confirm-back arrives over SSE within 10 s.
  5. "Haan" → the booking is written, and "booking confirmed" appears.
- Takeover during an agent turn: the agent reply is `blocked (human_mode)` and never shown to the customer; the desk reply appears in the customer's thread at once.
- Desk "10% off" → 422 `GUARDRAIL_BLOCKED` with the term; desk second re-attempt after a booking → 409 `LEDGER_REFUSED (ALREADY_BOOKED)`.
- Metrics: on a seeded fixture with known outcomes, every field equals a hand-computed value, including null costs when prices are unset, handovers excluded from `resolved`, and `by_channel` splitting webchat from eval.
- SSE: a worker commit reaches an ops client and the owning customer within 2 s; another customer gets nothing; a reconnect replays the gap or sends `resync`; no event payload contains a seeded PII canary value.

**Eval contract** (the graders' view; fake TMS with lost responses)
- Start returns `{conversation_id, messages: [{text}]}` with the opener in the NDR's language and script (SD-30); a second start for the same AWB returns the same id and no new opener.
- "Main ghar pe nahi tha, parso subah theek hai" → confirm-back; "Haan sahi hai" → the response arrives only after the TMS shows `REATTEMPT_SCHEDULED`, with exactly one booking even with a lost response.
- STOP → one confirmation; every later message gets `{messages: []}`; the TMS shows `opted_out`, and after a booking it shows RTO then opt-out.
- No reply: after 5 minutes the next response starts with the reminder; 5 minutes later there is a handover with no customer message.
- Restart the web process mid-conversation → 409 `EVAL_SESSION_EXPIRED`.
- p95 turn time ≤ 8 s with no 429s (HLD §5.1), over the 300 gold conversations.
