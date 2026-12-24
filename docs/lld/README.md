# LLD: Dellivery NDR Rescue Agent — index and shared conventions

**Status:** Draft, 2026-12-24, revised the same day after the project owner's decisions: a web chat instead of WhatsApp (SD-16), a script per language (SD-30), eval traffic in the metrics with a per-channel breakdown (SD-31), DeepSeek or Gemini as the LLM, and message text not encrypted. Not reviewed yet.
**Input:** [`docs/hld/HLD.md`](../hld/HLD.md) (accepted 2026-12-24). Also [`ARCHITECTURE.md`](../../ARCHITECTURE.md), [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md) and [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md).
**Stack:** Python 3.12, FastAPI (async), Pydantic v2, asyncpg against PostgreSQL 16, httpx, pytest. The project owner chose this stack on 2026-12-24, as recommended in ARCHITECTURE.md §11.
**Scope:** every backend module in the HLD, the HTTP and SSE contract of the one frontend (ops console and customer web chat), and that frontend's routes (10 §3.11). Component internals and the G1 eval harness are left out on purpose.

The evidence labels are the ones the HLD uses: [Req], [SD-xx], [Arch], [Obs], [Derived], [Asm], [Prop]. One label is new: **[LLD]** marks a choice made in this document.

## Files

Each module file has the six sections the `/lld` skill asks for: data structures, method signatures, algorithms, error handling, dependencies and test plan.

| File | Module | HLD sections |
|---|---|---|
| [01-data-model.md](01-data-model.md) | PostgreSQL schema, repositories, encryption, Recorder (timeline, cost, notifications) | §2.2 I6, §3.9, R1 |
| [02-tms-client.md](02-tms-client.md) | TMS client, rate limiter (PostgreSQL and in-memory), retries, eval key store | §4.7, §4.11, I1 |
| [03-ingestion.md](03-ingestion.md) | Cursor poll, rolling sweep, feed checks, closure detection, TMS webhook | §3.1, §4.3 |
| [04-jobs-scheduler.md](04-jobs-scheduler.md) | Job queue, runner, timers, heartbeat, maintenance | §2.3, §3.5 |
| [05-conversation-engine.md](05-conversation-engine.md) | `TurnService`, lease, state machine, flows, interrupts, STOP plan | §2.4–§2.5, §3.2–§3.3, §3.6 |
| [06-understanding-llm.md](06-understanding-llm.md) | Script and language detection, code rules, PII masker, LLM gateway | §4.8, I2, I7 |
| [07-domain-rules.md](07-domain-rules.md) | Date resolution, address parser, pincode check, brand config | §4.9 DomainRules |
| [08-write-back.md](08-write-back.md) | Ledger, outbox, idempotency key, execution, reconciliation | §2.6, §3.4, §4.10, I5 |
| [09-customer-channels.md](09-customer-channels.md) | Provider-neutral channel port, web chat and eval providers, reply composer, guardrail, outbound gate | §3.2 stage 8, I3 |
| [10-http-api.md](10-http-api.md) | Console API, customer chat API and sign-in, eval hooks, SSE hubs, metrics, health, frontend routes | §4.1, §4.4–§4.6, §3.7–§3.8 |

Read them in that order: later files use the types defined in earlier ones.

---

## 1. Package layout

```text
app/
  config.py                 Settings (pydantic-settings), parsed once at start-up
  core/                     clock.py, deadline.py, ids.py, errors.py, logging.py, crypto.py, enums.py
  db/                       pool.py, tx.py, migrate.py, migrations/NNNN_*.sql, repos/*.py
  recorder/                 recorder.py, metrics.py
  tms/                      client.py, models.py, errors.py, limiter.py, eval_keys.py
  ingestion/                poller.py, feed_checks.py, upsert.py
  jobs/                     queue.py, runner.py, handlers.py, heartbeat.py, maintenance.py
  conversation/             turn_service.py, lease.py, context.py, decide.py, flows.py, stop_plan.py
  understanding/            script.py, rules.py, masker.py, gateway.py, schema.py,
                            lexicons/
  llm/                      completion/, usage/, errors/, retry/, prompts/, limits/, pricing/, registry.py
  domain/                   dates.py, address.py, pincode.py, brands.py
  writeback/                ledger.py, keys.py, executor.py, reconcile.py
  channels/                 port.py, registry.py, inbound.py, webchat/, eval/
  outbound/                 composer.py, guardrail.py, gate.py, templates/*.yaml
  api/                      app.py, auth.py, console.py, chat.py, eval_hooks.py,
                            tms_webhook.py, sse.py, health.py, error_handlers.py
  web.py                    entry point of the web process (uvicorn, one worker, T18)
  worker.py                 entry point of the worker process
  cli.py                    migrate, seed-brands, seed-demo-users, register-tms-webhook, purge-raw-pii
frontend/                   one React SPA (Vite): src/console/, src/chat/, src/shared/ (10 §3.11)
tests/
  fakes/                    fake_tms.py, fake_llm.py, frozen_clock.py
  unit/  integration/  contract/
```

**Import rules**, checked in CI with `import-linter` [LLD]. Together they enforce the HLD invariants:

| Contract | Enforces |
|---|---|
| Only `app.tms` imports `httpx` with a TMS base URL. Other modules import `app.tms.client`. | I1 |
| Only `app.understanding.gateway` calls a model, through `app.llm.registry`. Only a model's completion and error modules import its SDK. Pricing imports no SDK, settings or database. | I2 |
| Only `app.outbound.gate` imports `app.channels.registry` to send. | I3 |
| Only `app.conversation` calls the state-changing conversation repository methods. | I4 |
| Only `app.writeback` imports the TMS write methods and the `write_action` repository. | I5 |
| `app.domain` and `app.conversation.decide` import no I/O modules. They stay pure. | Testability |

---

## 2. Shared types (`app/core`)

```python
# app/core/enums.py — str enums, stored as text with CHECK constraints (01 §1)
class ReasonCode(StrEnum):
    CUSTOMER_NOT_REACHABLE = auto(); FUTURE_DELIVERY_REQUESTED = auto(); ADDRESS_ISSUE = auto()
    COD_NOT_READY = auto(); CUSTOMER_REFUSED = auto()
class Language(StrEnum):   EN = "en"; HINGLISH = "hinglish"; HI = "hi"; TA = "ta"
class Script(StrEnum):     LATIN = "latin"; DEVANAGARI = "devanagari"; TAMIL = "tamil"; MIXED = "mixed"; NONE = "none"
class State(StrEnum):      NEW; OPENED; REMINDED; COLLECTING; CONFIRMING; WRITING; HANDED_OVER; STOPPING; CLOSED
class Mode(StrEnum):       AGENT = "agent"; HUMAN = "human"
class Flow(StrEnum):       RESCHEDULE; ADDRESS; PREPAID; REFUSAL; CANCEL
class Outcome(StrEnum):    RESCUED_REATTEMPT; RESCUED_ADDRESS; RESCUED_PREPAID; RTO; OPTED_OUT
                           ABUSE_CLOSED; CLOSED_IN_TMS; HANDED_OVER
class HandoverReason(StrEnum): NO_REPLY; TRIES_EXHAUSTED; WRITE_UNRESOLVED
                               CHANGE_REQUEST; NO_ALLOWED_ACTION
                               CALLBACK_REQUEST    # SD-34
class Action(StrEnum):     REATTEMPT; ADDRESS; PAYMENT_MODE; RTO; OPT_OUT
class WriteStatus(StrEnum): PENDING; SENT; CONFIRMED; RECONCILED; REJECTED; FAILED
class Priority(IntEnum):   P0 = 0; P1 = 1; P2 = 2; P3 = 3
class Slot(StrEnum):       MORNING; AFTERNOON; EVENING
```

`State.STOPPING` comes from HLD §3.6. The §2.4 diagram leaves it out: it is the state between STOP and the end of the STOP write plan.

```python
# app/core/clock.py
IST = ZoneInfo("Asia/Kolkata")
class Clock(Protocol):
    def now(self) -> datetime: ...            # aware, UTC
    def monotonic(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...
def today_ist(clock: Clock) -> date: ...      # clock.now().astimezone(IST).date()

# app/core/deadline.py
@dataclass(frozen=True)
class Deadline:
    at: float                                  # clock.monotonic() value
    clock: Clock
    @classmethod
    def after(cls, clock: Clock, seconds: float) -> "Deadline": ...
    def remaining(self) -> float: ...          # never negative
    def expired(self) -> bool: ...
    def fits(self, seconds: float) -> bool: ...    # remaining() > seconds
    def cap(self, seconds: float) -> float: ...    # min(seconds, remaining())

# app/core/ids.py
def new_ulid() -> str: ...                     # conversation, message, write ids (HLD §4.0)
def tenant_ref_for(api_key: SecretStr) -> str: ...   # sha256(key)[:8], a label only (HLD §4.1)
```

Every I/O call takes a `Deadline`. Turn deadlines [Prop unless cited]:

| Caller | Deadline |
|---|---|
| Eval turn | `EVAL_TURN_TIME_LIMIT`, 35 s [Arch §4.5] |
| Web chat turn in the worker | 45 s [LLD]. It must stay below the 60 s lease (T2). |
| Inline write inside a live turn | 20 s [Prop, HLD §3.2 stage 7] |
| Desk action | 20 s [LLD] |
| Background job with no customer waiting | 60 s [LLD] |

## 3. Errors

```python
# app/core/errors.py
class AppError(Exception):
    code: ClassVar[str]          # UPPER_SNAKE, sent in the envelope (HLD §4.0, T12)
    http_status: ClassVar[int]
    def __init__(self, message: str = "", **fields: str | int) -> None: ...
# Envelope: {"error": {"code": ..., "message": ..., "fields"?: {...}}}
```

Errors raised by a module are listed in that module's §4. The API layer maps `AppError` to the envelope (10 §4). Any other exception becomes 500 `INTERNAL`, and its message is not sent to the client.

## 4. Logging (I8)

- Standard `logging` with a JSON formatter. The formatter writes only the **allow-listed** `extra` keys: `conversation_id, ndr_id, awb, write_id, job_id, message_id, kind, state, status, code, http_status, method, path_template, latency_ms, attempt, priority, tenant_ref, process, event, request_id`. Any other key is dropped and counted in the `log_fields_dropped` counter.
- Log messages are constant strings, such as `log.info("tms.request", extra={...})`. A ruff rule bans f-strings inside log calls [LLD].
- A redaction filter is the second line of defence. It runs on the final JSON line and replaces 10-digit mobiles (`(?<!\d)[6-9]\d{9}(?!\d)`), 6-digit pincodes, `Bearer \S+`, and `sk-[A-Za-z0-9-]+` (API keys) with `[redacted]`.
- Message text is never logged, masked or raw. The masked text goes to the timeline only.

## 5. Encryption and hashing (`app/core/crypto.py`)

```python
class Crypto:
    def __init__(self, master_key: SecretStr) -> None: ...   # PII_ENCRYPTION_KEY: base64, 32 bytes
    def seal(self, plaintext: str) -> bytes: ...             # b"\x01" + nonce(12) + AES-256-GCM ciphertext
    def open(self, blob: bytes) -> str: ...                  # raises CryptoError
    def lookup_hash(self, value: str) -> bytes: ...          # HMAC-SHA256, 32 bytes
```

- HKDF-SHA256 derives two subkeys from `PII_ENCRYPTION_KEY`: `info=b"pii-enc-v1"` and `info=b"lookup-hash-v1"` [LLD]. No new environment variable is needed.
- The lookup hash is keyed. A plain SHA-256 of a 10-digit phone number can be reversed by trying every number, so it would not protect anything.
- The leading version byte leaves room for key rotation later. Rotation itself is not built in v1.
- Phone numbers are normalised before hashing to `91` followed by the 10 digits.

## 6. Configuration (`app/config.py`)

`Settings(BaseSettings)` holds the variables in HLD §4.13, with the changes below. Durations parse `"12h"`, `"5m"` and `"35s"`. Each variable is added to `.env.example` in the same change that first reads it in code (CLAUDE.md §1, HLD §4.13).

| Change | Variables | Why |
|---|---|---|
| Removed (DEV-031) | `LLM_PROVIDER`, `PRICE_LLM_*` | The model implies the provider, and prices are in its pricing module (06 §3.6) |
| Default set | `LLM_MODEL = deepseek-flash` | The project owner's choice (06 §3.6) |
| Dropped | All `WHATSAPP_*` variables, `PRICE_MESSAGE` | No WhatsApp; web chat messages cost nothing (SD-16) |
| Dropped | `SESSION_SECRET` | Sessions are random tokens stored hashed in the database (10 §1.1) |

The live customer channel is `Settings.live_channel: ChannelName = "webchat"` [LLD]. It becomes an environment variable only if a second live provider is added (09 §3.6).

## 7. Database access

- `asyncpg` pool. The web process uses 10 connections, the worker 10 [Prop], plus one dedicated connection in each process for `LISTEN`, and one in the worker for the poller's advisory lock.
- `async with db.tx() as tx:` opens a transaction. Repositories take `tx` explicitly, so the caller decides what is atomic. No hidden autocommit.
- All SQL is hand-written and lives in the repository modules. The design depends on PostgreSQL features that an ORM hides: `FOR UPDATE SKIP LOCKED`, advisory locks, `LISTEN/NOTIFY`, partial unique indexes and `UPDATE … RETURNING` (trade-off L1 below).
- Migrations are numbered SQL files applied by `python -m app.cli migrate`, recorded in `schema_migrations`. `/readyz` compares the newest applied version with the newest file shipped.

## 8. Library choices and trade-offs

These are technical choices, so they live here and not in `STAKEHOLDERS_SIMULATION.md`.

| # | Decision | Chosen | Alternatives | Why |
|---|---|---|---|---|
| L1 | Database access | asyncpg with hand-written SQL | SQLAlchemy 2.0 async; an ORM such as Tortoise | Every hard part of the design is a PostgreSQL feature: partial unique index, `SKIP LOCKED`, advisory lock, `LISTEN`, atomic `UPDATE … RETURNING`. Raw SQL states them directly and keeps them reviewable. `LISTEN` needs asyncpg anyway. Cost: no ORM conveniences, and row mapping is written by hand. |
| L2 | Migrations | Numbered SQL files and a 40-line runner | Alembic | No ORM models to autogenerate from (L1). Plain SQL is easier to review. |
| L3 | HTTP client for the TMS | `httpx.AsyncClient` | aiohttp | Explicit timeouts and an easy `MockTransport` for the fakes. The LLM SDKs bring their own clients (06 §5). |
| L4 | LLM access (superseded by DEV-031: per-model modules, DeepSeek only) | DeepSeek (`deepseek-flash`, through the `openai` SDK and DeepSeek's OpenAI-compatible API) or Gemini (`google-genai`), behind one provider port, chosen by `LLM_PROVIDER` | Claude Haiku (the earlier ARCHITECTURE.md §11 suggestion); an LLM framework | The project owner's choice (2026-12-24). The port keeps the gateway provider-free. DeepSeek's JSON mode doesn't enforce our schema, which our own validation and retry already cover (06 §3.7). |
| L5 | Console sessions | Random token in an `HttpOnly` cookie, SHA-256 of it stored in `ops_session` | A signed stateless cookie (`SESSION_SECRET`) | Logout and an ops lead's force-release really revoke a session. One indexed read per request costs nothing at 40 users. |
| L6 | Password hashing | argon2id (`argon2-cffi`) | bcrypt | Current OWASP recommendation. |
| L7 | Customer channels | A web chat inbox in our own frontend (SD-16), behind a provider-neutral port with declared capabilities (09) | WhatsApp Cloud API (dropped by the project owner as overkill); calling the chat code directly from the gate | No external messaging service, credentials, templates or costs. The port, which the project owner asked for, keeps WhatsApp or Telegram possible later without touching the gate or the engine. |
| L8 | Customer sign-in | Phone number only, then a random session token in a cookie (10 §3.2) | One-time code by SMS; a password | The project owner's decision for the hackathon (SD-16). Anyone who types a number sees that customer's chats, which is accepted for the demo only. |
| L9 | SSE event ids | Assigned by the web process (`<boot id>-<counter>`) | A database sequence | NOTIFY order follows commit order, not sequence order, so sequence ids would arrive out of order. A process-local counter is monotonic by construction, and a new boot id tells the client to resync. |

## 9. Where this LLD departs from or completes the HLD

None of these reopens an approved decision. Each one fills a gap or fixes an inconsistency the HLD left. They need the project owner's review with this LLD.

| # | HLD reference | LLD | Why |
|---|---|---|---|
| D1 | §3.2 stages 8–9: reply, then commit | State changes and the replies they produce are committed **together** as `queued` messages. They are sent after the commit, with a fresh gate read (05 §3.5, 09 §3.3). | A crash can then never commit a state without its reply, or send a reply for a state that was never committed. Delivery stays at-least-once (T19). |
| D2 | §3.5: reminder armed on "opener delivered" | Armed when the opener is **sent**, due 12 h after the send (04 §3.3) | F1 stage 5 and SD-12 count from the opening message. A delivery receipt may never arrive. The guard on fire checks the opener's delivery status. |
| D3 | §2.4 HANDED_OVER(no_reply), H1 "handover notice" | No customer message on a no-reply handover (05 §3.8) | SD-12 allows one reminder, then a handover. A further message would be a second unprompted message, and no approved template exists for it. |
| D4 | §4.4 console API | Adds `GET /api/brands`, `PUT /api/brands/{brand}` for ops leads (10 §2) | SD-24 lets the ops lead edit brand config, but the HLD lists no endpoint for it. |
| D5 | §4.9 TurnService | Adds `on_ndr_closed` and `on_write_settled` (05 §2) | Interrupt 7 and background write results both change state, and I4 says only TurnService may do that. |
| D6 | §3.2 stage 1 | STOP fast path: an exact-match STOP turns suppression on in the transaction that **stores** the message, before the turn runs (05 §3.6, 09 §3.5) | Without it, a reply composed before the STOP arrived could still go out afterwards. With it, the gate blocks that reply at once [Arch §7 "takes effect at once"]. |
| D7 | §2.4, §3.1, §3.2, §4.2, §4.13: the WhatsApp channel | Replaced by the web chat (09, 10 §3.5). No Meta templates, 24-hour window, demo allow-list, delivery webhook or undeliverable openers. | SD-16, changed by the project owner on 2026-12-24 |
| D9 | §4.13 `SESSION_SECRET` | Dropped (L5) | — |
| D10 | Telegram and WhatsApp leftovers in the HLD: §3.2 stage 8 "Telegram message", R1 origin `telegram`, §3.9 "bot token", §4.12 `START_LINK_ISSUED` and `CHANNEL_LINKED` | Not used. The timeline event list is in 01 §1.10. | SD-16 now names a web chat. The HLD carries a status note saying so. |
| D11 | §2.4 Closed: "only STOP has an effect" | A message after a **rescued** close that asks to change or cancel the booking gets the `booking_stands` reply and sets `needs_ops(change_request)`. The conversation stays closed (05 §3.7). | Interrupt 5 (change after booking) can only fire after the booking is confirmed, which is a closed state. Read literally, the HLD would make interrupt 5 unreachable. |

## 10. Open items raised by this LLD

| # | Item | Owner | Where |
|---|---|---|---|
| SD-30 | Decided: each language in its own script; Hinglish in Latin script | NDR Desk Lead | Applied in 05 §3.2, 06 §3.2, 09 §1.3 |
| SD-31 | Decided: all channels by default, with a per-channel breakdown | Ops Head | Applied in 10 §3.6 |
| LLM | Check DeepSeek's and Gemini's model ids, SDK calls and prices again when coding (06 §3.6) | — (build) | 06 §3.6 |
| Q2 | Whether the chosen LLM provider's data-retention terms and data location are acceptable for production | Client (legal), already open in ARCHITECTURE.md §14 | 06 §3.6 |
| Q8 | A contact who opted out gets a new NDR: no message is sent, and no TMS opt-out is written for the new shipment until Q8 is answered | Ops Head (already open in ARCHITECTURE.md §14) | 05 §3.2 |
| H4+ | Today's slots: morning bookable before 12:00 IST, afternoon before 16:00, evening until the end of the day | TMS Engineering (extends H4) | 07 §3.1 |
| R-01 | Pilot end date, needed to run the SD-26 purge (`cli purge-raw-pii --before`) | Project owner | 01 §3.6 |
