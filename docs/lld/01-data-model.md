# LLD 01: Data model, repositories and Recorder

Implements ARCHITECTURE.md §5.1 as amended by HLD R1, the PII boundary in HLD §3.9, and invariant I6 (append-only, masked timeline). Shared types are in [README §2](README.md#2-shared-types-appcore).

## 1. Data structures (PostgreSQL DDL)

Conventions:
- `text` with a `CHECK` constraint instead of PostgreSQL enum types, so adding a value is a one-line migration.
- `timestamptz` everywhere, always UTC.
- Columns named `*_enc` hold `Crypto.seal()` output: name, phone, address, drafts and write payloads (HLD §3.9). Message text is **not** encrypted: the project owner decided this on 2026-12-24, which matches HLD §3.9 ("raw, access-controlled"). Columns named `*_hash` hold `Crypto.lookup_hash()` output.
- `tenant_ref` is the 8-hex label of the TMS key (README §2). It is never the key.

### 1.1 Reference and access tables

```sql
CREATE TABLE schema_migrations (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE brand_config (
  brand            text PRIMARY KEY,                -- '_default' row covers unknown brands
  tone             text NOT NULL DEFAULT 'neutral' CHECK (tone IN ('neutral','warm','formal')),
  languages        text[] NOT NULL DEFAULT '{en,hinglish,hi,ta}',   -- opener languages only (SD-25)
  allowed_actions  text[] NOT NULL DEFAULT '{reattempt,address,prepaid}',  -- RTO and opt-out are always allowed (07 §3.4)
  ops_contact      text NOT NULL,                   -- demo: clearly fake placeholder (SD-22)
  updated_at       timestamptz NOT NULL DEFAULT now(),
  updated_by       text
);

CREATE TABLE ops_user (
  id             bigserial PRIMARY KEY,
  username       text NOT NULL UNIQUE,
  password_hash  text NOT NULL,                     -- argon2id
  role           text NOT NULL CHECK (role IN ('desk','ops_lead')),
  disabled       boolean NOT NULL DEFAULT false,
  created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ops_session (
  token_hash    bytea PRIMARY KEY,                  -- sha256(cookie token)
  user_id       bigint NOT NULL REFERENCES ops_user(id),
  created_at    timestamptz NOT NULL DEFAULT now(),
  expires_at    timestamptz NOT NULL,               -- created + 12 h [LLD]
  last_seen_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON ops_session (user_id);

-- customer web chat sign-in: phone number only, no password (SD-16)
CREATE TABLE customer_session (
  token_hash    bytea PRIMARY KEY,                  -- sha256(cookie token)
  tenant_ref    text NOT NULL,                      -- our own TMS tenant
  phone_hash    bytea NOT NULL,                     -- matches customer_contact.phone_hash
  created_at    timestamptz NOT NULL DEFAULT now(),
  expires_at    timestamptz NOT NULL                -- created + 7 days [LLD]
);
```

### 1.2 Contacts, shipments, NDRs

```sql
CREATE TABLE customer_contact (
  id                  text PRIMARY KEY,             -- ULID
  tenant_ref          text NOT NULL,
  phone_hash          bytea NOT NULL,
  phone_enc           bytea NOT NULL,
  name_enc            bytea NOT NULL,
  preferred_language  text CHECK (preferred_language IN ('en','hi','ta')),
  opted_out           boolean NOT NULL DEFAULT false,      -- suppression list, per contact (Q8)
  opted_out_at        timestamptz,
  created_at          timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_ref, phone_hash)
);

CREATE TABLE shipment (
  tenant_ref    text NOT NULL,
  awb           text NOT NULL,
  last_status   text,                 -- from TMS reads and write responses, e.g. 'RTO_CONFIRMED'
  status_at     timestamptz,
  PRIMARY KEY (tenant_ref, awb)
);

CREATE TABLE ndr_event (
  tenant_ref              text NOT NULL,
  ndr_id                  text NOT NULL,
  ndr_seq                 bigint NOT NULL,          -- numeric suffix of ndr_id (03 §3.2)
  awb                     text NOT NULL,
  brand                   text NOT NULL,
  reason_code             text NOT NULL,
  courier_remark          text,
  attempt_no              int NOT NULL,
  attempted_at            timestamptz NOT NULL,
  payment_mode            text NOT NULL,
  cod_amount              numeric(12,2),
  contact_id              text NOT NULL REFERENCES customer_contact(id),
  address_enc             bytea NOT NULL,           -- json {line1, city, pincode}
  items                   jsonb NOT NULL,           -- [{sku, name, qty}]: not PII
  first_contact_deadline  timestamptz NOT NULL,     -- attempted_at + 30 min
  is_new                  boolean NOT NULL,         -- first seen after the baseline sweep (T14, SD-06)
  tms_status              text NOT NULL CHECK (tms_status IN ('open','closed')),
  handled_by_us           boolean NOT NULL DEFAULT false,   -- SD-10
  first_seen_at           timestamptz NOT NULL DEFAULT now(),
  last_seen_open_at       timestamptz,              -- set whenever a feed page shows it open
  closed_seen_at          timestamptz,
  PRIMARY KEY (tenant_ref, ndr_id),
  FOREIGN KEY (tenant_ref, awb) REFERENCES shipment(tenant_ref, awb)
);
CREATE INDEX ON ndr_event (tenant_ref, ndr_seq);
CREATE INDEX ON ndr_event (tenant_ref, awb);
CREATE INDEX ON ndr_event (tenant_ref, tms_status) WHERE tms_status = 'open';
```

### 1.3 Conversations

```sql
CREATE TABLE conversation (
  id                     text PRIMARY KEY,          -- ULID
  tenant_ref             text NOT NULL,
  ndr_id                 text NOT NULL,
  channel                text NOT NULL,             -- 'webchat' | 'eval' | later providers (09 §1)
  flow                   text NOT NULL,
  state                  text NOT NULL,
  mode                   text NOT NULL DEFAULT 'agent' CHECK (mode IN ('agent','human')),
  assigned_to            bigint REFERENCES ops_user(id),
  language               text,                      -- latest detected customer language
  version                int NOT NULL DEFAULT 1,    -- console optimistic concurrency (If-Match)
  lease_owner            text,
  lease_token            bigint NOT NULL DEFAULT 0, -- fencing token, +1 on every acquire
  lease_until            timestamptz,
  draft_enc              bytea,                     -- json Draft (05 §1.3): may hold address PII
  tries                  jsonb NOT NULL DEFAULT '{}',   -- {question_key: count} (SD-22)
  declined               text[] NOT NULL DEFAULT '{}',  -- fixes the customer declined (fallbacks)
  stop_plan              jsonb,                     -- 05 §3.6
  outcome                text,
  outcome_reason         text,                      -- HandoverReason, or 'suppressed_contact'
  needs_ops              boolean NOT NULL DEFAULT false,
  needs_ops_reason       text,
  abuse_flag             boolean NOT NULL DEFAULT false,
  reminder_sent_at       timestamptz,
  opened_at              timestamptz,               -- opener committed: "attempted" (§2.1)
  first_contact_at       timestamptz,               -- opener delivered (SD-23)
  last_inbound_at        timestamptz,
  last_message_at        timestamptz,
  resolved_at            timestamptz,
  created_at             timestamptz NOT NULL DEFAULT now(),
  updated_at             timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_ref, ndr_id) REFERENCES ndr_event(tenant_ref, ndr_id),
  CHECK (state IN ('NEW','OPENED','REMINDED','COLLECTING','CONFIRMING','WRITING',
                   'HANDED_OVER','STOPPING','CLOSED'))
);
-- one active conversation per NDR (T16)
CREATE UNIQUE INDEX conversation_one_active_per_ndr ON conversation (tenant_ref, ndr_id) WHERE state <> 'CLOSED';
CREATE INDEX ON conversation (state, updated_at DESC);
CREATE INDEX ON conversation (needs_ops) WHERE needs_ops;
CREATE INDEX ON conversation (opened_at);
CREATE INDEX ON conversation (tenant_ref, ndr_id);       -- the chat lists a contact's conversations via ndr_event
```

### 1.4 Messages

```sql
CREATE TABLE message (
  id                    text PRIMARY KEY,           -- ULID: time-ordered
  conversation_id       text REFERENCES conversation(id),   -- null for unknown-sender inbound
  channel               text NOT NULL,
  direction             text NOT NULL CHECK (direction IN ('in','out')),
  author                text NOT NULL CHECK (author IN ('customer','agent','human','system')),
  author_user_id        bigint REFERENCES ops_user(id),
  kind                  text NOT NULL CHECK (kind IN ('opener','reply','reminder','stop_confirm',
                                                      'handover','human','inbound')),
  text                  text,                       -- plain text, not encrypted (project owner, 2026-12-24)
  content               jsonb NOT NULL DEFAULT '{}', -- template keys and language for outbound; {} for inbound
  language              text,
  external_id           text,                       -- web chat: the browser's client_message_id (dedupe)
  delivery              text NOT NULL CHECK (delivery IN ('queued','sent','delivered','read','failed',
                                                          'blocked','awaiting_pickup','received')),
  delivery_error        text,                       -- provider error kind:code
  block_reason          text,
  processed_at          timestamptz,                -- inbound: set by the turn that handled it (05 §3.3)
  created_at            timestamptz NOT NULL DEFAULT now(),
  sent_at               timestamptz,
  delivered_at          timestamptz
);
CREATE UNIQUE INDEX message_external_id ON message (channel, external_id) WHERE external_id IS NOT NULL;
CREATE INDEX ON message (conversation_id, created_at);
CREATE INDEX ON message (delivery, created_at) WHERE delivery IN ('queued','awaiting_pickup');
```

### 1.5 Write actions (outbox)

```sql
CREATE TABLE write_action (
  id                text PRIMARY KEY,               -- ULID
  conversation_id   text NOT NULL REFERENCES conversation(id),
  tenant_ref        text NOT NULL,
  ndr_id            text NOT NULL,
  awb               text NOT NULL,
  action            text NOT NULL CHECK (action IN ('reattempt','address','payment_mode','rto','opt_out')),
  payload_enc       bytea NOT NULL,                 -- canonical JSON; the address holds PII
  payload_hash      text NOT NULL,                  -- 16 hex (HLD §4.10)
  idempotency_key   text NOT NULL,                  -- not unique: a failed write may be re-requested with the same key (08 §3.1)
  key_ref           text NOT NULL CHECK (key_ref IN ('own','eval')),
  source            text NOT NULL CHECK (source IN ('agent','human')),
  created_by        bigint REFERENCES ops_user(id),
  status            text NOT NULL CHECK (status IN ('pending','sent','confirmed','reconciled','rejected','failed')),
  reject_code       text,
  replayed          boolean NOT NULL DEFAULT false,
  attempts          int NOT NULL DEFAULT 0,
  first_attempt_at  timestamptz,
  last_attempt_at   timestamptz,
  next_retry_at     timestamptz,                    -- null: no background retry (eval, or final)
  retry_round       int NOT NULL DEFAULT 0,         -- index into the +1/+5/+15/+60 min schedule
  settled_at        timestamptz,
  created_at        timestamptz NOT NULL DEFAULT now()
);
-- Ledger L1: at most one active or successful write per (NDR, action)
CREATE UNIQUE INDEX write_action_ledger_l1 ON write_action (tenant_ref, ndr_id, action)
  WHERE status IN ('pending','sent','confirmed','reconciled');
CREATE INDEX ON write_action (conversation_id);
CREATE INDEX ON write_action (tenant_ref, awb, action, status);
CREATE INDEX ON write_action (idempotency_key);
```

### 1.6 Timeline, cost, jobs, poll state, rate limits, operations

```sql
CREATE TABLE timeline_event (
  id               bigserial PRIMARY KEY,
  tenant_ref       text NOT NULL,
  awb              text NOT NULL,
  ndr_id           text,
  conversation_id  text,
  write_id         text,
  type             text NOT NULL,                   -- §1.10
  source           text NOT NULL CHECK (source IN ('ingestion','agent','human','tms','system')),
  at               timestamptz NOT NULL DEFAULT now(),
  details          jsonb NOT NULL DEFAULT '{}'      -- masked only (I6, §3.3)
);
CREATE INDEX ON timeline_event (tenant_ref, awb, id);
CREATE INDEX ON timeline_event (conversation_id, id);
-- I6: append-only
CREATE FUNCTION timeline_no_change() RETURNS trigger LANGUAGE plpgsql AS
  $$ BEGIN RAISE EXCEPTION 'timeline_event is append-only'; END $$;
CREATE TRIGGER timeline_append_only BEFORE UPDATE OR DELETE ON timeline_event
  FOR EACH ROW EXECUTE FUNCTION timeline_no_change();

CREATE TABLE cost_record (
  id               bigserial PRIMARY KEY,
  conversation_id  text NOT NULL REFERENCES conversation(id),
  component        text NOT NULL CHECK (component IN ('llm')),   -- web chat messages cost nothing
  units            jsonb NOT NULL,                  -- {provider, model, input, output, cache_hit}
  cost_inr         numeric(12,4),                   -- null while prices are unset (Q1)
  latency_ms       int,
  at               timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON cost_record (conversation_id);

CREATE TABLE job (
  id               bigserial PRIMARY KEY,
  kind             text NOT NULL,                   -- 04 §1.1
  conversation_id  text,
  write_id         text,
  message_id       text,
  priority         smallint NOT NULL,
  sort_at          timestamptz NOT NULL,            -- order inside a priority (deadline for first contact)
  due_at           timestamptz NOT NULL,
  status           text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','dead')),
  attempts         int NOT NULL DEFAULT 0,
  max_attempts     int NOT NULL DEFAULT 8,
  locked_by        text,
  locked_until     timestamptz,
  dedupe_key       text,
  last_error       text,                            -- exception class and code only, never PII
  created_at       timestamptz NOT NULL DEFAULT now(),
  finished_at      timestamptz
);
CREATE UNIQUE INDEX job_dedupe_active ON job (dedupe_key) WHERE dedupe_key IS NOT NULL AND status IN ('queued','running');
CREATE INDEX job_claimable ON job (priority, sort_at) WHERE status = 'queued';
CREATE INDEX job_stale ON job (locked_until) WHERE status = 'running';

CREATE TABLE poll_state (
  tenant_ref               text PRIMARY KEY,        -- our own key only
  id_prefix                text,                    -- learned at baseline (03 §3.2)
  cursor_seq               bigint,
  cursor_page              int,
  baseline_started_at      timestamptz,
  baseline_completed_at    timestamptz,             -- new versus backlog line (T14)
  last_full_sweep_at       timestamptz,
  sweep_page               int NOT NULL DEFAULT 1,
  sweep_cycle_started_at   timestamptz,
  sweep_cycle_new_found    int NOT NULL DEFAULT 0,
  cursor_trusted           boolean NOT NULL DEFAULT true,
  clean_full_cycles        int NOT NULL DEFAULT 0,
  force_full_sweep         boolean NOT NULL DEFAULT false,
  last_total               int,
  updated_at               timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE rate_key (key_label text PRIMARY KEY, blocked_until timestamptz);
CREATE TABLE rate_window (
  key_label     text NOT NULL,
  window_start  timestamptz NOT NULL,               -- date_trunc('minute', now())
  used          int NOT NULL DEFAULT 0,
  used_by_class int[] NOT NULL DEFAULT '{0,0,0,0}', -- P0..P3, for dashboards
  PRIMARY KEY (key_label, window_start)
);

CREATE TABLE pincode_cache (
  pincode      text PRIMARY KEY,                    -- not linked to a person
  valid        boolean NOT NULL,
  serviceable  boolean NOT NULL,
  checked_at   timestamptz NOT NULL
);

CREATE TABLE process_heartbeat (
  process     text PRIMARY KEY,                     -- 'web:<host>:<pid>' | 'worker:<host>:<pid>'
  role        text NOT NULL CHECK (role IN ('web','worker')),
  started_at  timestamptz NOT NULL,
  last_seen   timestamptz NOT NULL,
  version     text
);

CREATE TABLE alert (
  kind        text PRIMARY KEY,                     -- HLD §4.4 kinds, plus 'jobs_dead', 'feed_id_pattern_changed'
  raised_at   timestamptz NOT NULL,
  detail      jsonb NOT NULL DEFAULT '{}',          -- ids and counts only
  cleared_at  timestamptz                           -- null while active
);
```

### 1.7 Entity relationships

```mermaid
erDiagram
  CUSTOMER_CONTACT ||--o{ NDR_EVENT : "receives"
  SHIPMENT ||--o{ NDR_EVENT : "has"
  NDR_EVENT ||--o{ CONVERSATION : "at most one active"
  CONVERSATION ||--o{ MESSAGE : contains
  CONVERSATION ||--o{ WRITE_ACTION : produces
  CONVERSATION ||--o{ COST_RECORD : incurs
  CONVERSATION ||--o{ JOB : schedules
  SHIPMENT ||--o{ TIMELINE_EVENT : records
  OPS_USER ||--o{ CONVERSATION : "assigned"
  OPS_USER ||--o{ OPS_SESSION : has
  BRAND_CONFIG ||--o{ NDR_EVENT : "governs (by name)"
```

### 1.8 Python row models

Repositories return frozen Pydantic models. Encrypted columns are decrypted only on request, through an explicit `reveal()` call, so a row can be passed around without exposing PII:

```python
class Sealed(BaseModel, frozen=True):
    blob: bytes
    def reveal(self, crypto: Crypto) -> str: ...      # the only way to plaintext

class ConversationRow(BaseModel, frozen=True):
    id: str; tenant_ref: str; ndr_id: str; channel: ChannelName; flow: Flow; state: State
    mode: Mode; assigned_to: int | None; language: Language | None; version: int
    lease_token: int; draft: Sealed | None; tries: dict[str, int]; declined: tuple[str, ...]
    stop_plan: StopPlan | None; outcome: Outcome | None; outcome_reason: str | None
    needs_ops: bool; needs_ops_reason: str | None; reminder_sent_at: datetime | None
    opened_at: datetime | None; first_contact_at: datetime | None; last_inbound_at: datetime | None
    resolved_at: datetime | None; updated_at: datetime
```

`NdrRow`, `ContactRow`, `MessageRow`, `WriteRow`, `JobRow` and `PollStateRow` follow the same pattern, with one field per column.

### 1.9 Masked details

```python
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-:.]{1,64}$")]   # ids, enums, error codes
DetailValue = int | float | bool | None | Code | MaskedText | list[Code]
MaskedDetails = dict[str, DetailValue]
```

`MaskedText` can only be created by the PII masker (06 §1.3). A free-form string is therefore a type error in timeline details.

### 1.10 Timeline event types

This replaces HLD §4.12 without the Telegram leftovers (README D10):

`NDR_INGESTED, NDR_CLOSED_IN_TMS, CONVERSATION_OPENED, CONVERSATION_RESUMED, CONVERSATION_CLOSED, MESSAGE_IN, MESSAGE_OUT, MESSAGE_DELIVERY, MESSAGE_BLOCKED, LLM_CALL, INTENT, VALIDATION_FAILED, CONFIRM_REQUESTED, CONFIRMED, WRITE_REQUESTED, WRITE_REFUSED, WRITE_ATTEMPT, WRITE_CONFIRMED, WRITE_REPLAYED, WRITE_REJECTED, WRITE_RECONCILED, WRITE_FAILED, REMINDER_SENT, HANDED_OVER, TAKEOVER, HANDBACK, OPTED_OUT, ABUSE_FLAGGED, GUARDRAIL_TRIPPED, OPS_RESOLVED`

## 2. Method signatures

### 2.1 Repositories (`app/db/repos/`)

Every method takes `tx: Tx` as its first argument. Only the methods that matter for the invariants are listed. The rest are plain CRUD.

```python
class ConversationRepo:
    async def get(self, tx, conversation_id: str) -> ConversationRow: ...           # raises NotFound
    async def get_active_for_ndr(self, tx, tenant_ref: str, ndr_id: str) -> ConversationRow | None: ...
    async def active_for_address(self, tx, channel: ChannelName, address_hash: bytes) -> list[ConversationRow]: ...
    async def insert(self, tx, row: NewConversation) -> ConversationRow: ...
    # used only by app.conversation (I4):
    async def try_acquire_lease(self, tx, conversation_id: str, owner: str, ttl_s: int) -> LeaseGrant | None: ...
    async def commit_fenced(self, tx, conversation_id: str, lease: LeaseGrant, changes: ConversationChanges) -> int: ...
        """UPDATE ... WHERE id=$1 AND lease_owner=$2 AND lease_token=$3. Returns the new version.
        Raises FencingLost when no row matches."""
    async def release_lease(self, tx, conversation_id: str, lease: LeaseGrant) -> None: ...
    # console operations that do not need the lease (HLD §3.7):
    async def set_mode(self, tx, conversation_id: str, *, expected_version: int, mode: Mode,
                       assigned_to: int | None, allow_from_user: int | None) -> int | None: ...

class ContactRepo:
    async def upsert(self, tx, tenant_ref: str, phone_e164: str, name: str,
                     preferred_language: str | None) -> ContactRow: ...
    async def set_opted_out(self, tx, contact_id: str) -> bool: ...    # True when it changed
    async def get_fresh_opt_out(self, tx, contact_id: str) -> bool: ...   # the gate's fresh read (I3)

class MessageRepo:
    async def insert_inbound(self, tx, m: NewInbound) -> MessageRow | None: ...   # None on duplicate external_id
    async def insert_outbound(self, tx, m: NewOutbound) -> MessageRow: ...        # delivery='queued'
    async def mark_sent(self, tx, message_id: str, external_id: str | None, delivery: str) -> None: ...
    async def apply_status(self, tx, channel: ChannelName, external_id: str, status: DeliveryStatus,
                           error: str | None) -> MessageRow | None: ...           # monotonic, §3.4
    async def take_awaiting_pickup(self, tx, conversation_id: str) -> list[MessageRow]: ...  # FOR UPDATE, then delivered

class WriteRepo:            # used only by app.writeback (I5); 08 §2
class JobRepo:              # 04 §2
class PollStateRepo, RateRepo, AlertRepo, PincodeCacheRepo, BrandRepo, SessionRepo, UserRepo
```

### 2.2 Recorder (`app/recorder/recorder.py`)

```python
class Recorder:
    """The only writer of timeline_event, cost_record and pg_notify (HLD §2.1)."""
    async def timeline(self, tx: Tx, *, tenant_ref: str, awb: str, type: TimelineType,
                       source: Source, details: MaskedDetails = {}, ndr_id: str | None = None,
                       conversation_id: str | None = None, write_id: str | None = None) -> None: ...
    async def cost(self, tx: Tx, *, conversation_id: str, component: Literal["llm", "message"],
                   units: dict[str, int | str], latency_ms: int | None) -> Decimal | None: ...
        """Prices the units from Settings (PRICE_*). Returns null when a needed price is unset (Q1)."""
    async def notify(self, tx: Tx, event: ChangeEvent) -> None: ...
        """SELECT pg_notify('rescue_events', <json>). PostgreSQL delivers it only if tx commits,
        so this is 'after commit' (HLD §3.8)."""
    async def raise_alert(self, tx: Tx, kind: AlertKind, detail: dict[str, int | str]) -> None: ...
    async def clear_alert(self, tx: Tx, kind: AlertKind) -> None: ...

ChangeEvent = ConversationUpdated | MessageCreated | WriteUpdated | AlertChanged   # ids and status only (HLD §4.5)
```

## 3. Algorithms

### 3.1 Fenced commit

```sql
UPDATE conversation
   SET state=$4, flow=$5, draft_enc=$6, tries=$7, declined=$8, outcome=$9, outcome_reason=$10,
       needs_ops=$11, needs_ops_reason=$12, language=$13, stop_plan=$14, …,
       version = version + 1, updated_at = now()
 WHERE id = $1 AND lease_owner = $2 AND lease_token = $3
RETURNING version;
```

`ConversationChanges` is a partial update. Only the columns it sets are written. `mode` and `assigned_to` are **never** in it, so a takeover that lands mid-turn is not overwritten (HLD §3.7).

### 3.2 Lease acquire

```sql
UPDATE conversation
   SET lease_owner = $2, lease_token = lease_token + 1, lease_until = now() + make_interval(secs => $3)
 WHERE id = $1 AND (lease_until IS NULL OR lease_until < now())
RETURNING lease_token;
```

The statement runs in its own short transaction. No connection is held while the turn runs (T2).

### 3.3 Masked details check

`Recorder.timeline` validates `details` against `MaskedDetails` with Pydantic in strict mode, so a plain `str` is rejected. The check runs in production as well as in tests [LLD]. A failing check raises `UnmaskedDetail` and rolls back the caller's transaction: a lost event is better than a leaked one.

### 3.4 Monotonic delivery status

The rank is `queued 0 < sent 1 < delivered 2 < read 3`. `failed` applies only while the current status is `queued` or `sent`. A status update applies only if its rank is higher than the current one. Duplicate or out-of-order webhooks are therefore harmless (HLD §4.2).

### 3.5 Priced cost

- LLM: `(input − cache_hit) × PRICE_LLM_INPUT_PER_MTOK + cache_hit × PRICE_LLM_CACHED_INPUT_PER_MTOK + output × PRICE_LLM_OUTPUT_PER_MTOK`, divided by 10^6, with prices in INR. If the cached price is unset, cache hits are charged at the full input price, which overstates the cost.
- Messages cost nothing on the web chat, so there is no message component (SD-16).
- Providers whose price changes with the time of day (DeepSeek has off-peak prices) are priced at the configured rate. Configure the peak rate, so the cost is not understated [LLD].
- If the input or output price is unset, `cost_inr` is null and the metrics report `prices_configured: false` (HLD §4.4).

### 3.6 Raw-PII purge (SD-26)

`cli purge-raw-pii --before <date>` runs in one transaction per 1,000 conversations:
1. For conversations whose `resolved_at` or `updated_at` is before the date: null `draft_enc`.
2. For their messages: replace `text` with its masked form (06 §3.4).
3. For their writes: replace `payload_enc` with the sealed masked payload.
4. For contacts with no conversation after the date: replace `phone_enc` and `name_enc` with sealed `"[purged]"`. `phone_hash` is kept, so the suppression list still works.

The timeline, outcomes and cost records are not touched. The date to pass is open item R-01 (README §10).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Fencing token mismatch | `commit_fenced` updates 0 rows | Raise `FencingLost`. The caller rolls back, including any outbox rows, and raises alert `lease_lost` with the conversation id. | The turn's effects are dropped. The job runs again and decides afresh. |
| Unique violation on `write_action_ledger_l1` | asyncpg `UniqueViolationError` with that constraint name | Write-back re-reads and applies L5 or refuses as duplicate (08 §3.1) | None |
| Unique violation on `conversation_one_active_per_ndr` | Constraint name | Ingestion: ignore. Eval start: re-read and return the existing conversation (T16). | None |
| Unknown or unmasked timeline detail | Pydantic strict validation | `UnmaskedDetail`, transaction rolled back, error logged with the detail **key** only | The action fails loudly in tests and is visible in logs |
| Update or delete on the timeline | Trigger | Exception. It is a bug. | — |
| Decrypt fails | `CryptoError` (wrong key, corrupt blob) | Show `[unreadable]` in the console. Log the column name. Never fall back to the raw blob. | Desk sees a placeholder |
| Database unavailable | `asyncpg` connection errors | Web returns 503 `DB_UNAVAILABLE`. The worker's loops back off from 1 s up to 30 s. `/readyz` fails. | Console and chat unavailable. A customer's message gets an error, and the chat screen offers a retry with the same `client_message_id`. |

## 5. Dependencies

- PostgreSQL 16 (managed). Extensions: none.
- `asyncpg`, `pydantic` v2, `cryptography` (AES-GCM, HKDF), `python-ulid`.
- Internal: `app.core` only.

## 6. Test plan

**Unit**
- `Crypto`: seal and open round trip; tampered blob raises; `lookup_hash` is stable for one key and differs between keys; phone normalisation (`+91 98765 43210`, `09876543210` and `9876543210` give one hash).
- `MaskedDetails`: rejects a plain `str`, accepts `Code`, `MaskedText` and numbers; rejects a `Code` with a space.
- Delivery rank: every pair of statuses in both orders.
- Cost pricing: with all prices set, with one unset (gives null), with cache tokens.

**Integration** (real PostgreSQL in Docker, migrations applied)
- L1 index: two concurrent inserts of an active `reattempt` for one NDR; exactly one succeeds. A `rejected` row does not block a new `pending` row.
- One active conversation per NDR; a `CLOSED` row does not block.
- Lease: acquire twice gives `None` the second time; acquire after expiry increments the token; `commit_fenced` with an old token raises `FencingLost`; a takeover (`set_mode`) between acquire and commit is preserved after the commit.
- Timeline trigger rejects `UPDATE` and `DELETE`.
- `pg_notify` inside a rolled-back transaction is never received by a listener.
- Purge: after `purge-raw-pii`, no `text` and no `*_enc` column of an affected row contains a PII canary value, timeline rows are unchanged, and a purged opted-out contact is still blocked by the gate.
- Migrations: apply from empty, then re-run, which must do nothing.
