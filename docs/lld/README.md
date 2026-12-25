# LLD: Dellivery NDR Rescue Agent — index and shared conventions

**Status:** Reviewed and approved by the project owner (2026-12-25). Reconciled with the code on 2026-12-25: the code (`app/`, `frontend/`, `eval_harness/`, `tests/`) is the source of truth, and every file here describes it as built. Earlier decisions folded in: a web chat instead of WhatsApp (SD-16), a script per language (SD-30), eval traffic in the metrics with a per-channel breakdown (SD-31), one registered model with per-model modules and USD costs (SD-49, DEV-031), message text not encrypted, and graders' keys stored sealed (DEV-032). The deviations of [`docs/deviations.md`](../deviations.md) are resolved into these files.
**Input:** [`docs/hld/HLD.md`](../hld/HLD.md) (accepted 2026-12-24). Also [`ARCHITECTURE.md`](../../ARCHITECTURE.md), [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md) and [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md).
**Stack:** Python 3.12, FastAPI (async), Pydantic v2, asyncpg against PostgreSQL 18, httpx, the `openai` SDK (for DeepSeek), pytest, import-linter and ruff; React 19, React Router 7, Vite, TypeScript and Vitest for the frontend. The project owner chose this stack on 2026-12-24 (ARCHITECTURE.md §11) and PostgreSQL 18 (DEV-001).
**Scope:** every backend module in the HLD, the HTTP and SSE contract of the one frontend (ops console and customer web chat), that frontend's routes (10 §3.12), and the G1 eval harness (10 §3.10). Frontend component internals and styling are not designed here.

The evidence labels are the ones the HLD uses: [Req], [SD-xx], [Arch], [Obs], [Derived]. One label is new: **[LLD]** marks a choice made in this document and approved with it.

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
| [10-http-api.md](10-http-api.md) | Console API, customer chat API and sign-in, eval hooks, SSE hubs, metrics, health, frontend routes, eval harness | §4.1, §4.4–§4.6, §3.7–§3.8, G1 |

Read them in that order: later files use the types defined in earlier ones.

---

## 1. Package layout

```text
app/
  config.py                 Settings (pydantic-settings), parsed once at start-up
  core/                     clock.py, deadline.py, ids.py, errors.py, logging.py, crypto.py, enums.py,
                            records.py (row models), replies.py, writes.py, channels.py
  db/                       pool.py, tx.py, errors.py, migrate.py, migrations/000N_*.sql, repos/*.py
  recorder/                 recorder.py, details.py (MaskedDetails), events.py (NOTIFY events)
  tms/                      client.py, models.py, errors.py, limiter.py, eval_keys.py
  ingestion/                poller.py, checks.py, upsert.py
  jobs/                     queue.py, runner.py, handlers.py, heartbeat.py, monitor.py, maintenance.py, purge.py
  conversation/             turn_service.py, lease.py, types.py, decide.py, flows.py
  understanding/            script.py, rules.py, masker.py, gateway.py, schema.py, lexicons/
  llm/                      types.py, client.py, registry.py, completion/, usage/, errors/, retry/,
                            prompts/ (understand_v1.md), limits/, pricing/
  domain/                   dates.py, address.py, pincode.py, brands.py, data/
  writeback/                ledger.py, keys.py, executor.py, reconcile.py, reads.py
  channels/                 port.py, registry.py, inbound.py, webchat/, eval/
  outbound/                 composer.py, guardrail.py, gate.py, templates/*.yaml, promise_terms.yaml
  api/                      app.py, errors.py, auth.py, console.py, brands.py, chat.py, eval.py,
                            tms_webhook.py, sse.py, metrics.py, health.py, static.py
  web.py                    entry point of the web process (uvicorn, one worker, T18)
  worker.py                 entry point of the worker process
  cli.py                    migrate, seed-brands, seed-demo-users, purge-raw-pii
frontend/                   one React SPA (Vite): src/console/, src/chat/, src/shared/ (10 §3.12)
eval_harness/               the G1 replay and scoring (10 §3.10)
scripts/                    setup.sh, server.sh, test-unit.sh, test-integration.sh, eval-harness.sh,
                            smoke-llm.sh, lint_imports.py, check_test_isolation.py, env_setup.py
tests/
  unit/                     no database or network; each suite has its own fakes (DEV-002)
  integration/              real PostgreSQL 18; fake_tms.py, virtual_time.py; contract and soak tests here
```

`scripts/check_test_isolation.py` fails the unit run if the unit and integration suites import each other. The eval harness takes only `tests/integration/fake_tms.py` from the tests.

**Import rules** (`.importlinter`), run by `scripts/lint_imports.py` in `scripts/test-unit.sh` and CI. The script leaves out module names that do not exist, because import-linter refuses unknown names. Together the contracts enforce the HLD invariants:

| Contract | Enforces |
|---|---|
| `app.core` imports no other `app` package | Layering |
| Only `app.tms` and the LLM completion modules import `httpx` | I1 |
| Only the model completion and error modules import an LLM SDK (`openai`) | I2 |
| `app.llm.registry`, `app.llm.client` and `app.llm.completion` are imported only by `app.understanding.gateway` (and each other) | I2 |
| `app.llm.pricing` imports no SDK, `httpx`, settings, database, client, registry or completion | Pricing is independent (SD-49) |
| `app.channels.registry` is imported only by `app.outbound.gate`, and by `app.web` and `app.worker`, which wire it up | I3 |
| `app.db.repos.write` is imported only by `app.writeback` | I5 |
| `app.domain`, `app.conversation.decide` and `app.conversation.flows` import no I/O module (`httpx`, `asyncpg`, `openai`, `app.db`, `app.tms`, `app.recorder`, `app.jobs`, `app.writeback`, `app.channels`, `app.outbound`, `app.api`). The two exceptions are `app.domain.pincode` (TMS errors and the cache) and `app.domain.brands` (the table and the recorder). | Testability |

I4 (only `app.conversation` calls the state-changing conversation repository methods) and the method-level half of I5 (only write-back calls the TMS write methods) cannot be expressed as import rules; they rest on review and on the tests.

---

## 2. Shared types (`app/core`)

```python
# app/core/enums.py — str enums, stored as text with CHECK constraints (01 §1)
class ReasonCode(StrEnum):       # upper-case values, as the TMS sends them
    CUSTOMER_NOT_REACHABLE = "CUSTOMER_NOT_REACHABLE"; FUTURE_DELIVERY_REQUESTED = "…"; ADDRESS_ISSUE = "…"
    COD_NOT_READY = "…"; CUSTOMER_REFUSED = "…"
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
class Source(StrEnum):     INGESTION; AGENT; HUMAN; TMS; SYSTEM
ChannelName = NewType("ChannelName", str)   # "webchat", "eval"; here, not in channels: Settings needs it
class TimelineType, AlertKind, JobKind      # 01 §1.10, 04 §1.1; AlertKind lists every alert raised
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

Every I/O call takes a `Deadline`. Turn deadlines:

| Caller | Deadline |
|---|---|
| Eval turn | `EVAL_TURN_TIME_LIMIT`, 35 s [Arch §4.5]; the lease wait is 10 s less |
| Turn in the worker (`process_inbound`, `first_contact`, `stop_plan`) | 60 s, the same as the lease (T2), below the job runner's 75 s handler timeout |
| Inside a turn | the LLM call at most 12 s, the pincode check 8 s, each write 20 s, all capped by the turn's deadline (05 §2) |
| Desk action | 20 s, with a 5 s lease wait |
| Background write retry | 60 s (08 §3.3) |
| TMS set-up calls (`register_webhook`, `create_test_ndr`) | 60 s |

## 3. Errors

```python
# app/core/errors.py
class AppError(Exception):
    code: ClassVar[str] = "INTERNAL"   # UPPER_SNAKE, sent in the envelope (HLD §4.0, T12)
    http_status: ClassVar[int] = 500
    def __init__(self, message: str = "", **fields: str | int) -> None: ...
    def to_envelope(self) -> dict: ...  # {"error": {"code": ..., "message": ..., "fields"?: {...}}}
class ConfigError(AppError): ...       # a missing setting, file or seed: the process does not start
```

Errors raised by a module are listed in that module's §4. The API layer maps `AppError` to the envelope (10 §4). Any other exception becomes 500 `INTERNAL`, and its message is not sent to the client.

## 4. Logging (I8)

- Standard `logging` with a JSON formatter (`app/core/logging.py`), configured once per process by `configure_logging("web" | "worker")`. Each line has `ts`, `level`, `logger`, `message` and `process`. The formatter writes only the **allow-listed** `extra` keys: `conversation_id, ndr_id, awb, write_id, job_id, message_id, kind, state, status, code, http_status, method, path_template, latency_ms, attempt, priority, tenant_ref, process, event, request_id`. Any other key is dropped and counted (`log_fields_dropped()`). `process` is set by `configure_logging`, because Python's logging reserves that name in `extra`.
- Log messages are constant strings, such as `log.info("tms.request", extra={...})`. Ruff rule G004 bans f-strings in log calls.
- Redaction is the second line of defence. It runs on the message and on every value except the id fields (`conversation_id`, `ndr_id`, `awb`, `write_id`, `job_id`, `message_id`, `request_id`, `tenant_ref`), whose digit runs look like pincodes (DEV-009). It replaces with `[redacted]`: `Bearer <token>`; `sk-…` API keys; mobiles (10 digits, optionally with `+91`, `91` or `0` in front and one space or hyphen inside); and 6-digit pincodes (also `ddd ddd`) not attached to letters or other digits, so an AWB such as `DLVA43B100000` is kept. Devanagari and Tamil digits are matched too.
- An exception is logged as its type and its code locations only (`exc_type`, `stack`), never its message: exception messages can carry customer data.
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
- Phone numbers are normalised before hashing (`normalise_phone`) to `91` followed by the 10 digits. It accepts `+91`, `91`, `0091` or `0` in front, spaces, brackets, dots and hyphens, and Devanagari or Tamil digits. Anything else, or a number that does not end up as 10 digits, raises `ValueError` (the message never holds the input).

## 6. Configuration (`app/config.py`)

`Settings(BaseSettings)` holds the variables in HLD §4.13, with the changes below. `.env.example` lists every variable with a placeholder (CLAUDE.md §1). Durations parse `"35s"`, `"5m"`, `"12h"` and `"1d"`, and must be positive. An empty value or a `your-…-here` placeholder counts as not set; unknown variables are ignored. `require(name)` raises `ConfigError` for a setting a process needs but does not have. `load_settings()` reads the environment and `.env` (or `NDR_ENV_FILE`).

| Change | Variables | Why |
|---|---|---|
| Removed (DEV-031) | `LLM_PROVIDER`, `PRICE_LLM_*` | The model implies the provider, and prices are in its pricing module (06 §3.6) |
| Default set | `LLM_MODEL = deepseek-flash` | The project owner's choice (06 §3.6) |
| Dropped | All `WHATSAPP_*` variables, `PRICE_MESSAGE` | No WhatsApp; web chat messages cost nothing (SD-16) |
| Dropped | `SESSION_SECRET` | Sessions are random tokens stored hashed in the database (10 §1.1) |
| Added | `WEB_HOST`, `WEB_PORT` (default `127.0.0.1:8000`) | A container must listen on `0.0.0.0` |
| Added | `FRONTEND_DIST` (default `frontend/dist`) | Where the built frontend is served from (10 §3.12) |
| Added | `POSTGRES_PASSWORD` | Docker Compose only |
| Defaults | `APP_ENV=development`; `RATE_CEILING_P0..P3` = 27/20/12/8; `EVAL_HOOKS_ENABLED=false`; `EVAL_TURN_TIME_LIMIT=35s`; `EVAL_NO_REPLY_DELAY=5m`; `NO_REPLY_REMINDER_DELAY` and `NO_REPLY_HANDOVER_DELAY` = 12h; `POLL_INTERVAL=60s`; `SWEEP_TARGET_CYCLE=15m` | — |

The live customer channel is the property `Settings.live_channel`, always `webchat` [LLD]. It becomes an environment variable only if a second live provider is added (09 §3.6). `Settings.rate_ceilings` maps the priority classes to their ceilings.

## 7. Database access

- `asyncpg` pool (`app/db/pool.py`). Dedicated connections are opened outside the pool: in the web process one for the SSE `LISTEN`; in the worker one for the job runner's `LISTEN job_ready`, one for the brand-config `LISTEN`, and one for the poller's advisory lock and `LISTEN poll_hint`. A connection error raises `DatabaseUnavailable` (503).
- `async with db.tx() as tx:` opens a transaction. Repositories take `tx` explicitly, so the caller decides what is atomic. No hidden autocommit.
- All SQL is hand-written and lives in the repository modules. The design depends on PostgreSQL features that an ORM hides: `FOR UPDATE SKIP LOCKED`, advisory locks, `LISTEN/NOTIFY`, partial unique indexes and `UPDATE … RETURNING` (trade-off L1 below).
- Migrations are numbered SQL files (`0001_init`, `0002_cost_usd`, `0003_eval_key`) applied by `python -m app.cli migrate`, recorded in `schema_migrations`. Re-running applies nothing. `/readyz` checks that the newest file shipped has been applied.

## 8. Library choices and trade-offs

These are technical choices, so they live here and not in `STAKEHOLDERS_SIMULATION.md`.

| # | Decision | Chosen | Alternatives | Why |
|---|---|---|---|---|
| L1 | Database access | asyncpg with hand-written SQL | SQLAlchemy 2.0 async; an ORM such as Tortoise | Every hard part of the design is a PostgreSQL feature: partial unique index, `SKIP LOCKED`, advisory lock, `LISTEN`, atomic `UPDATE … RETURNING`. Raw SQL states them directly and keeps them reviewable. `LISTEN` needs asyncpg anyway. Cost: no ORM conveniences, and row mapping is written by hand. |
| L2 | Migrations | Numbered SQL files and a 40-line runner | Alembic | No ORM models to autogenerate from (L1). Plain SQL is easier to review. |
| L3 | HTTP client for the TMS | `httpx.AsyncClient` | aiohttp | Explicit timeouts and an easy `MockTransport` for the fakes. The LLM SDKs bring their own clients (06 §5). |
| L4 | LLM access | One registered model, `deepseek-flash`, through the `openai` SDK and DeepSeek's OpenAI-compatible API; everything model-specific in per-feature modules under `app/llm/`, chosen by `LLM_MODEL` (06 §3.6, DEV-031) | Two providers (DeepSeek or Gemini) behind one port, chosen by `LLM_PROVIDER`; Claude Haiku (the earlier ARCHITECTURE.md §11 suggestion); an LLM framework | The project owner's choice (2026-12-24, SD-49): a model cannot be swapped by configuration without its integration code, and its prices live with it. DeepSeek's JSON mode doesn't enforce our schema, which our own validation and retry cover (06 §3.7). |
| L5 | Console sessions | Random token in an `HttpOnly` cookie, SHA-256 of it stored in `ops_session` | A signed stateless cookie (`SESSION_SECRET`) | Logout and an ops lead's force-release really revoke a session. One indexed read per request costs nothing at 40 users. |
| L6 | Password hashing | argon2id (`argon2-cffi`) | bcrypt | Current OWASP recommendation. |
| L7 | Customer channels | A web chat inbox in our own frontend (SD-16), behind a provider-neutral port with declared capabilities (09) | WhatsApp Cloud API (dropped by the project owner as overkill); calling the chat code directly from the gate | No external messaging service, credentials, templates or costs. The port, which the project owner asked for, keeps WhatsApp or Telegram possible later without touching the gate or the engine. |
| L8 | Customer sign-in | Phone number only, then a random session token in a cookie (10 §3.2) | One-time code by SMS; a password | The project owner's decision for the hackathon (SD-16). Anyone who types a number sees that customer's chats, which is accepted for the demo only. |
| L9 | SSE event ids | Assigned by the web process (`<boot id>-<counter>`) | A database sequence | NOTIFY order follows commit order, not sequence order, so sequence ids would arrive out of order. A process-local counter is monotonic by construction, and a new boot id tells the client to resync. |

## 9. Where this LLD completes the HLD

Each item fills a gap or fixes an inconsistency the HLD left. The project owner approved them with this LLD (2026-12-25), and the HLD now states the same.

| # | HLD reference | LLD | Why |
|---|---|---|---|
| D1 | §3.2 stages 8–9: reply, then commit | State changes and the replies they produce are committed **together** as `queued` messages. They are sent after the commit, with a fresh gate check (05 §3.5, 09 §3.3). | A crash can then never commit a state without its reply, or send a reply for a state that was never committed. Delivery stays at-least-once (T19). |
| D2 | §3.5: reminder armed at first contact | Armed when the opener is **committed**, due 12 h later (04 §3.3); the guard on fire checks that the opener was sent | F1 stage 5 and SD-12 count from the opening message. A delivery receipt may never arrive. |
| D3 | §2.4 HANDED_OVER(no_reply) | No customer message on a no-reply handover (05 §3.8) | SD-12 allows one reminder, then a handover. A further message would be a second unprompted message. |
| D4 | §4.4 console API | Adds `GET /api/brands`, `PUT /api/brands/{brand}` for ops leads (10 §2) | SD-24 lets the ops lead edit brand config. |
| D5 | §4.9 TurnService | Adds `on_ndr_closed` and `on_write_settled` (05 §2) | Interrupt 7 and background write results both change state, and I4 says only TurnService may do that. |
| D6 | §3.2 stage 1 | STOP fast path: an exact-match STOP turns suppression on in the transaction that **stores** the message, before the turn runs (05 §3.6, 09 §3.5) | Without it, a reply composed before the STOP arrived could still go out afterwards [Arch §7 "takes effect at once"]. |
| D7 | The customer channel | A web chat in our own frontend (09, 10 §3.5). No templates, session window, demo allow-list or delivery webhook. | SD-16 |
| D9 | `SESSION_SECRET` | Dropped (L5) | — |
| D11 | §2.4 Closed: "only STOP has an effect" | A message after a **rescued** close that asks to change or cancel the booking gets the `booking_stands` reply and sets `needs_ops(change_request)`. The conversation stays closed (05 §3.7). | Interrupt 5 (change after booking) can only fire after the booking is confirmed, which is a closed state. |

## 10. Open questions

Only these remain open. Each is a question for a stakeholder or about an external system; the code's current behaviour is stated in the file cited.

| # | Question | Owner | Current behaviour | Where |
|---|---|---|---|---|
| Q2 | Are the LLM provider's data-retention terms and data location acceptable for production? | Client (legal); ARCHITECTURE.md §14 | Only masked text is sent (I2) | 06 §3.6 |
| Q8 | A contact who opted out gets a new NDR: should that shipment's TMS opt-out be written, or any message sent? | Ops Head; ARCHITECTURE.md §14 | No message and no TMS write: the conversation closes as `opted_out (suppressed_contact)` | 05 §3.2 |
| Q10 | How does the TMS authenticate its webhook calls? | TMS Engineering; ARCHITECTURE.md §14 | Any caller is accepted; the webhook only hints the poller | 03 §3.9 |
| H4+ | Are today's slot cut-offs (morning before 12:00 IST, afternoon before 16:00, evening all day) what the TMS enforces? | TMS Engineering | Enforced in code; a `BAD_SLOT` raises `tms_validation_mismatch` | 07 §3.1 |
| R-01 | When does the pilot end? `purge-raw-pii --before` needs that date plus 30 days (SD-26). | Project owner | The purge is run by hand with an explicit date | 01 §3.6 |
| ingestion-1 | If the TMS changes its NDR id prefix, how are ids stored under the old prefix ordered against the new ones? | TMS Engineering | The prefix is relearned on sweep page 1 and the cursor restarts at 0; old ids keep their old numbers | 03 §3.2 |
| ingestion-2 | Should an NDR whose conversation is closed by us be marked closed in `ndr_event`? | TMS Engineering | It stays `open` until the closure check sees it; closed conversations are not checked, so open-NDR counts include them | 03 §3.5 |
| domain-1 | Is pincode serviceability the same for every TMS tenant? | TMS Engineering | One cache shared by every key | 07 §3.3 |
| api-1 | Behind a proxy, should the login limit trust a forwarded client address? | Project owner | No proxy header is trusted: the limit is per username and peer IP | 10 §3.1 |
