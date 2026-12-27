# LLD: Dellivery NDR Rescue Agent — index and shared conventions

**Status:** Reviewed and approved by the project owner (2026-12-25). Reconciled with the code on 2026-12-25: the code (`app/`, `frontend/`, `eval_harness/`, `tests/`) is the source of truth, and every file here describes it as built. Earlier decisions folded in: a web chat instead of WhatsApp (SD-16), a script per language (SD-30), eval traffic in the metrics with a per-channel breakdown (SD-31), one registered model with per-model modules and USD costs (SD-49, DEV-031), message text not encrypted, and graders' keys stored sealed (DEV-032). The deviations of [`docs/deviations.md`](../deviations.md) are resolved into these files.
**Input:** [`ARCHITECTURE.md`](../../ARCHITECTURE.md), which since 2026-12-26 also holds the former high-level design. Also [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md) and [`PROJECT_REQUIREMENTS.md`](../../PROJECT_REQUIREMENTS.md). This LLD adds detail to them and does not repeat or change their decisions. If a module needs something different, update the higher document in the same change (`CLAUDE.md` §3).
**Stack:** Python 3.12, FastAPI (async), Pydantic v2, asyncpg against PostgreSQL 18, httpx, the `openai` SDK (for DeepSeek), pytest, import-linter and ruff; React 19, React Router 7, Vite, TypeScript and Vitest for the frontend. The project owner chose this stack on 2026-12-24 (ARCHITECTURE.md §11) and PostgreSQL 18 (DEV-001).
**Scope:** every backend module in ARCHITECTURE.md §3, the HTTP and SSE contract of the one frontend (ops console and customer web chat), that frontend's routes (10 §3.12), and the G1 eval harness (10 §3.10). Frontend component internals and styling are not designed here.

Labels show where a claim comes from: [Req] the requirements, [SD-xx] a stakeholder decision, [Arch] ARCHITECTURE.md, [Obs] seen in the sandbox, [Derived] computed from the data files, **[LLD]** a choice made here. T-numbers are design decisions: those not in §8 are in ARCHITECTURE.md §12.

## Files

Each module file has the six sections the `/lld` skill asks for: data structures, method signatures, algorithms, error handling, dependencies and test plan.

| File | Module | ARCHITECTURE.md |
|---|---|---|
| [01-data-model.md](01-data-model.md) | PostgreSQL schema, repositories, encryption, Recorder (timeline, cost, notifications) | §5, I6 |
| [02-tms-client.md](02-tms-client.md) | TMS client, rate limiter (PostgreSQL and in-memory), retries, eval key store | §6.1, I1 |
| [03-ingestion.md](03-ingestion.md) | Tail poll, sweep, closures, catch-up after downtime, TMS webhook | §4.1, §6.1 |
| [04-jobs-scheduler.md](04-jobs-scheduler.md) | Job queue, runner, timers, heartbeat, maintenance | §2.2, §4.4 (timers), §8 |
| [05-conversation-engine.md](05-conversation-engine.md) | `TurnService`, lease, state machine, flows, interrupts, STOP plan | §4.2, §4.4, §4.5, I4 |
| [06-understanding-llm.md](06-understanding-llm.md) | Script and language detection, code rules, PII masker, LLM gateway | §5.3, §6.2, I2, I7 |
| [07-domain-rules.md](07-domain-rules.md) | Date resolution, address parser, pincode check, brand config | §3, T24, T25 |
| [08-write-back.md](08-write-back.md) | Ledger, outbox, idempotency key, execution, reconciliation | §4.3, I5 |
| [09-customer-channels.md](09-customer-channels.md) | Provider-neutral channel port, web chat and eval providers, reply composer, guardrail, outbound gate | §3, §7, I3 |
| [10-http-api.md](10-http-api.md) | Console API, customer chat API and sign-in, eval hooks, SSE hubs, metrics, health, frontend routes, eval harness | §4.5, §6.2, §7, G1 |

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
  ingestion/                poller.py, store.py, upsert.py
  jobs/                     queue.py, runner.py, handlers.py, heartbeat.py, monitor.py, maintenance.py, purge.py
  conversation/             turn_service.py, lease.py, types.py, decide.py, flows.py
  understanding/            script.py, rules.py, masker.py, gateway.py, schema.py, lexicons/
  llm/                      types.py, client.py, registry.py, completion/, usage/, errors/, retry/,
                            prompts/ (understand_v5.md, read_reason_v2.md), limits/, pricing/
  domain/                   dates.py, address.py, pincode.py, brands.py, reasons.py, data/
  writeback/                ledger.py, keys.py, executor.py, reconcile.py, reads.py
  channels/                 port.py, registry.py, inbound.py, webchat/, eval/
  outbound/                 composer.py, guardrail.py, gate.py, templates/*.yaml, promise_terms.yaml
  api/                      app.py, errors.py, auth.py, console.py, brands.py, chat.py, eval.py,
                            tms_webhook.py, sse.py, metrics.py, health.py, static.py
  web.py                    entry point of the web process (uvicorn, one worker, T18)
  worker.py                 entry point of the worker process
  cli.py                    migrate, seed-brands, seed-demo-users, purge-raw-pii
frontend/                   one React SPA (Vite): src/console/, src/chat/, src/shared/ (10 §3.12)
eval_harness/               the G1 replay and scoring (10 §3.10); simulated/: our own TMS and chats (10 §3.13)
scripts/                    setup.sh, server.sh, test-unit.sh, test-integration.sh, eval-harness.sh,
                            smoke-llm.sh, lint_imports.py, check_test_isolation.py, env_setup.py
tests/
  unit/                     no database or network; each suite has its own fakes (DEV-002)
  integration/              real PostgreSQL 18; fake_tms.py, virtual_time.py; contract and soak tests here
```

`scripts/check_test_isolation.py` fails the unit run if the unit and integration suites import each other. The eval harness takes only `tests/integration/fake_tms.py` from the tests.

**Import rules** (`.importlinter`), run by `scripts/lint_imports.py` in `scripts/test-unit.sh` and CI. The script leaves out module names that do not exist, because import-linter refuses unknown names. Together the contracts enforce the invariants of ARCHITECTURE.md §2.3:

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
class ReasonReading(StrEnum):    # what an unfamiliar code means (SD-58): every ReasonCode, plus
    NOT_FIXABLE; UNKNOWN         # .reason gives the ReasonCode, or None for these two
class Language(StrEnum):   EN = "en"; HINGLISH = "hinglish"; HI = "hi"; TA = "ta"
class Script(StrEnum):     LATIN = "latin"; DEVANAGARI = "devanagari"; TAMIL = "tamil"; MIXED = "mixed"; NONE = "none"
class State(StrEnum):      NEW; OPENED; REMINDED; COLLECTING; CONFIRMING; WRITING; HANDED_OVER; STOPPING; CLOSED
class Mode(StrEnum):       AGENT = "agent"; HUMAN = "human"
class Flow(StrEnum):       RESCHEDULE; ADDRESS; PREPAID; REFUSAL; CANCEL; GENERAL
class Outcome(StrEnum):    RESCUED_REATTEMPT; RESCUED_ADDRESS; RESCUED_PREPAID; RTO; OPTED_OUT
                           ABUSE_CLOSED; OFF_TOPIC_CLOSED; CLOSED_IN_TMS; HANDED_OVER
class HandoverReason(StrEnum): NO_REPLY; TRIES_EXHAUSTED; WRITE_UNRESOLVED
                               CHANGE_REQUEST; NO_ALLOWED_ACTION
                               NOT_FIXABLE; WRONG_NUMBER; OTHER_REQUEST   # SD-60, SD-62
                               CALLBACK_REQUEST    # SD-34
class Action(StrEnum):     REATTEMPT; ADDRESS; PAYMENT_MODE; RTO; OPT_OUT
class WriteStatus(StrEnum): PENDING; SENT; CONFIRMED; RECONCILED; REJECTED; FAILED
class Priority(IntEnum):   P0 = 0; P1 = 1; P2 = 2; P3 = 3
class Slot(StrEnum):       MORNING; AFTERNOON; EVENING
class Source(StrEnum):     INGESTION; AGENT; HUMAN; TMS; SYSTEM
ChannelName = NewType("ChannelName", str)   # "webchat", "eval"; here, not in channels: Settings needs it
class TimelineType, AlertKind, JobKind      # 01 §1.10, 04 §1.1; AlertKind lists every alert raised
```

`State.STOPPING` is the state between STOP and the end of the STOP write plan (05 §3.6).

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
def new_ulid() -> str: ...                     # conversation, message, write ids
def tenant_ref_for(api_key: SecretStr) -> str: ...   # sha256(key)[:8], a label only
```

Every I/O call takes a `Deadline`. Turn deadlines:

| Caller | Deadline |
|---|---|
| Eval turn | `EVAL_TURN_TIME_LIMIT`, 35 s [Arch §4.5]; the lease wait is 10 s less |
| Turn in the worker (`process_inbound`, `first_contact`, `stop_plan`) | 60 s, the same as the lease (T2), below the job runner's 75 s handler timeout |
| Inside a turn | the LLM call at most 12 s, the pincode check and each write 35 s, all capped by the turn's deadline (05 §2) |
| Desk action | 20 s, with a 5 s lease wait |
| Background write retry | 60 s (08 §3.3) |
| TMS set-up calls (`register_webhook`, `create_test_ndr`) | 60 s |

## 3. Errors

```python
# app/core/errors.py
class AppError(Exception):
    code: ClassVar[str] = "INTERNAL"   # UPPER_SNAKE, sent in the envelope (T12)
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
- Message text is never logged, masked or raw, and the timeline holds only its message id. The one free text on the timeline is the masked ops-resolved note (10 §3.4).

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

`Settings(BaseSettings)` holds the variables below; `.env.example` lists each one with a comment and a placeholder (CLAUDE.md §1). Durations parse `"35s"`, `"5m"`, `"12h"` and `"1d"`, and must be positive. An empty value or a `your-…-here` placeholder counts as not set; unknown variables are ignored. `require(name)` raises `ConfigError` for a setting a process needs but does not have. `load_settings()` reads the environment and `.env` (or `NDR_ENV_FILE`).

| Variable | Purpose | Default |
|---|---|---|
| `APP_ENV` | `development` or `production`; API docs only in development | `development` |
| `WEB_HOST`, `WEB_PORT` | Where the web process listens; `0.0.0.0` in a container | `127.0.0.1`, `8000` |
| `FRONTEND_DIST` | Folder of the built frontend (10 §3.12) | `frontend/dist` |
| `DATABASE_URL` | PostgreSQL | — |
| `PII_ENCRYPTION_KEY` | Encryption at rest and the keyed hash (§5) | — |
| `TMS_BASE_URL`, `TMS_API_KEY` | Our TMS tenant. Without the key the worker runs jobs but no ingestion. | — |
| `RATE_CEILING_P0` … `RATE_CEILING_P3` | Rate-limit ceilings (02 §1.4) | 27, 20, 12, 8 |
| `LLM_API_KEY`, `LLM_MODEL` | The DeepSeek key, and the model, which must be registered (06 §3.6) | —, `deepseek-flash` |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `SARVAM_API_KEY` | Read only when `LLM_MODEL` names that provider's model | — |
| `EVAL_HOOKS_ENABLED` | Eval hooks on or off | `false` |
| `EVAL_TURN_TIME_LIMIT` | Limit of an eval turn | `35s` |
| `EVAL_NO_REPLY_DELAY` | Both no-reply waits of eval conversations (T17) | `5m` |
| `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY` | Live no-reply waits (SD-12) | `12h`, `12h` |
| `POLL_INTERVAL`, `SWEEP_TARGET_CYCLE` | Ingestion (03) | `60s`, `15m` |
| `WORKER_CONCURRENCY` | Job slots in one worker, split into lanes (04 §3.2) | `8` |
| `POSTGRES_PASSWORD` | Docker Compose only; not read by `Settings` | — |

Model prices are code, not configuration (06 §3.6). Sessions need no secret: they are random tokens stored hashed (10 §1.1).

The live customer channel is the property `Settings.live_channel`, always `webchat` [LLD]. It becomes an environment variable only if a second live provider is added (09 §3.6). `Settings.rate_ceilings` maps the priority classes to their ceilings.

## 7. Database access

- `asyncpg` pool (`app/db/pool.py`). Dedicated connections are opened outside the pool: in the web process one for the SSE `LISTEN`; in the worker one for the job runner's `LISTEN job_ready`, one for the brand-config `LISTEN`, and one for the poller's advisory lock and `LISTEN poll_hint`. A connection error raises `DatabaseUnavailable` (503).
- `async with db.tx() as tx:` opens a transaction. Repositories take `tx` explicitly, so the caller decides what is atomic. No hidden autocommit.
- All SQL is hand-written and lives in the repository modules. The design depends on PostgreSQL features that an ORM hides: `FOR UPDATE SKIP LOCKED`, advisory locks, `LISTEN/NOTIFY`, partial unique indexes and `UPDATE … RETURNING` (trade-off L1 below).
- Migrations are numbered SQL files (`0001_init`, `0002_cost_usd`, `0003_eval_key`) applied by `python -m app.cli migrate`, recorded in `schema_migrations`. Re-running applies nothing. `/readyz` checks that the newest file shipped has been applied.

## 8. Module-level choices and trade-offs

Choices that stay inside one module. Those that several modules depend on are in ARCHITECTURE.md §12, and business decisions in `STAKEHOLDERS_SIMULATION.md`. IDs are permanent, so gaps are expected. L1 to L6 in 08 are the ledger rules (ARCHITECTURE.md §4.3), not these.

| # | Decision | Chosen | Alternatives | Why |
|---|---|---|---|---|
| L1 | Database access | asyncpg with hand-written SQL | SQLAlchemy 2.0 async; an ORM such as Tortoise | Every hard part of the design is a PostgreSQL feature: partial unique index, `SKIP LOCKED`, advisory lock, `LISTEN`, atomic `UPDATE … RETURNING`. Raw SQL states them directly and keeps them reviewable. Cost: row mapping is written by hand. |
| L2 | Migrations | Numbered SQL files and a small runner | Alembic | No ORM models to autogenerate from (L1). Plain SQL is easier to review. |
| L3 | HTTP client for the TMS | `httpx.AsyncClient` | aiohttp | Explicit timeouts and an easy `MockTransport` for the fakes. The LLM SDKs bring their own clients (06 §5). |
| L5 | Console sessions | Random token in an `HttpOnly` cookie, only its SHA-256 stored; `Origin` check on writes | A signed stateless cookie | Logging out really ends a session, and the database holds nothing that can be replayed. One indexed read per request costs nothing at 40 users. |
| L6 | Password hashing | argon2id (`argon2-cffi`) | bcrypt | Current OWASP recommendation. |
| L9 | SSE event ids | Assigned by the web process (`<boot id>-<counter>`) | A database sequence | NOTIFY order follows commit order, not sequence order. A process-local counter always rises, and a new boot id tells the client to resync. |
| L10 | When the ledger is checked (08) | Every rule when a write is requested; L3 again before each send | Every rule before each send; at request only | A queued re-attempt must not undo a later RTO (SD-19). The other rules cannot change for a write already admitted. |
| L11 | Pincode cache key (07) | Tenant and pincode | Pincode only | Serviceability may differ between TMS tenants. The same pincode may be checked once per tenant. |
| L12 | Worker health (04) | Heartbeat rows; the web process raises `worker_stale` | An external monitor | A stopped worker is visible on the console with no extra infrastructure. |
| L13 | Serving the web pages (10) | The web process serves the built files when no route matched | A catch-all route; a separate web server | A catch-all would turn some 404s into 405s. |
| L14 | Raw PII purge (01) | A command, dry run by default, masking in place | Delete rows; a scheduled job | It cannot be undone, and its date is set when it is run (R-01). |
| L15 | Measuring accuracy (10) | Replay the gold samples through the eval API with a fake TMS | Score the model's labels alone | It measures what the customer and the TMS see. |
| T4 | Timers (04) | A guard when the job fires, no cancellation | Cancel the job when the customer replies | A cancellation that never happens can't cause a bug. Cost: a few jobs run and do nothing. |
| T12 | Error format (10) | The envelope the TMS uses | RFC 9457 problem+json | One error shape everywhere. The console only needs `code`. |
| T13 | Console pagination (10) | Keyset cursor | Offset | Stable while new rows keep arriving. |
| T14 | New versus backlog (03) | New = not found by the first load | Older than 30 minutes when found = backlog | The age rule would label a late-found new NDR as backlog and hide exactly the misses the metric is for (SD-06). |
| L16 | Telling which NDRs a sweep did not see (03) | The number of the last sweep, on the NDR | A timestamp per NDR; a list of seen IDs in memory | One column also tells which NDRs the poller has never seen, and which arrived during the sweep. It survives a restart and a clock change. |
| L17 | A sweep in doubt (03) | Look the NDRs up, at most 20 a sweep | Close them anyway; close nothing until the next sweep | The TMS answers for each one, so the poller never gets stuck and never guesses. |
| L18 | First load (03) | An ordinary sweep with four exceptions | A separate procedure | One resume pointer and one set of tests. Slower than the budget allows: 4 min for 2,000. |
| L19 | Records we cannot use (03) | A table of their own, sealed | Nullable columns in `ndr_event`; drop them | The rest of the code can rely on complete NDRs, and nothing is lost. |
| T16 | Eval start called twice (10) | Return the existing active conversation | Always start a new one | Avoids a double opener and conflicting writes if a grader retries. |
| T20 | City in an address write (05, 07) | Carried from the NDR and shown in the confirm-back | Ask for the city every time | The pincode endpoint returns no city. One question fewer. Mismatch risk: H11. |

## 9. Rules cited by ID

| # | Rule | Where |
|---|---|---|
| D1 | A state change and the replies it produces are committed together, the replies as `queued` messages, and sent after the commit with a fresh gate check. | 05 §3.5, 09 §3.3 |
| D2 | The reminder is armed when the opener is **committed**. Its guard checks that the opener was sent. | 04 §3.3 |
| D3 | A no-reply handover sends the customer nothing, because SD-12 allows one reminder only. | 05 §3.8 |
| D6 | An exact STOP turns suppression on in the transaction that **stores** the message, before the turn runs, so a reply composed earlier cannot still go out. | 05 §3.6, 09 §3.5 |
| D11 | After a **rescued** close, a request to change or cancel gets `booking_stands` and `needs_ops(change_request)`. The conversation stays closed. | 05 §3.7 |

## 10. Open questions

Questions about the system as a whole (Q and H numbers not listed here) are in ARCHITECTURE.md §14. These affect one module only.

| # | Question | Owner | Current behaviour | Where |
|---|---|---|---|---|
| H4 | How do clock times ("5 baje") map to slots, and until when can today's slots be booked? | TMS Engineering | Morning before 12:00 IST, afternoon before 16:00, evening all day; a `BAD_SLOT` raises `tms_validation_mismatch` | 07 §3.1 |
| H8 | Does the TMS enforce the no-Sunday rule? | TMS Engineering | Enforced in code either way | 07 §3.1 |
| H10 | How well are names typed in Devanagari or Tamil caught when the NDR has them only in Latin script? | Testing | Caught after a self-introduction marker | 06 §3.4 |
| R-01 | When does the pilot end? `purge-raw-pii --before` needs that date plus 30 days (SD-26). | Project owner | The purge is run by hand with an explicit date | 01 §3.6 |
