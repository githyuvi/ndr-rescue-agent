# LLD 01: Data model, repositories and Recorder

Implements ARCHITECTURE.md §5.1 (data model), the PII boundary in §5.3, and invariant I6 (append-only, masked timeline). Shared types are in [README §2](README.md#2-shared-types-appcore).

## 1. Data structures (PostgreSQL DDL)

Conventions:
- `text` with a `CHECK` constraint instead of PostgreSQL enum types, so adding a value is a one-line migration.
- `timestamptz` everywhere, always UTC.
- Columns named `*_enc` hold `Crypto.seal()` output: name, phone, address, drafts and write payloads. Message text is **not** encrypted (Arch §5.3). Columns named `*_hash` hold `Crypto.lookup_hash()` output.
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
  preferred_language  text,                         -- as the TMS sent it, any text; read at first contact (SD-58)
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
  ndr_seq                 bigint,                   -- unused; see §1.11
  awb                     text NOT NULL,
  brand                   text NOT NULL,
  reason_code             text NOT NULL,            -- as the TMS sent it, any text (SD-58)
  courier_remark          text,
  attempt_no              int NOT NULL,
  attempted_at            timestamptz NOT NULL,
  payment_mode            text NOT NULL,
  cod_amount              numeric(12,2),
  contact_id              text NOT NULL REFERENCES customer_contact(id),
  address_enc             bytea NOT NULL,           -- json {line1, city, pincode}
  items                   jsonb NOT NULL,           -- [{sku, name, qty}]: not PII
  first_contact_deadline  timestamptz NOT NULL,     -- attempted_at + 30 min
  is_new                  boolean NOT NULL,         -- first seen after the first load (T14, SD-06)
  tms_status              text NOT NULL CHECK (tms_status IN ('open','closed')),
  handled_by_us           boolean NOT NULL DEFAULT false,   -- SD-10; also set when we close its conversation
                                                    -- (SD-55); false again when that is reopened (SD-63)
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
  understood_reason      text,                      -- ReasonReading: what the LLM made of a reason code that is
                                                    -- not one of ours (SD-58); null when the code is known
  state                  text NOT NULL,
  mode                   text NOT NULL DEFAULT 'agent' CHECK (mode IN ('agent','human')),
  assigned_to            bigint REFERENCES ops_user(id),
  language               text,                      -- latest detected customer language
  version                int NOT NULL DEFAULT 1,    -- console optimistic concurrency (If-Match)
  lease_owner            text,
  lease_token            bigint NOT NULL DEFAULT 0, -- fencing token, +1 on every acquire
  lease_until            timestamptz,
  draft_enc              bytea,                     -- json Draft (05 §1.3): may hold address PII
  tries                  jsonb NOT NULL DEFAULT '{}',   -- {question_key: count} (SD-22), and off_topic (SD-61)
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
  payload_hash      text NOT NULL,                  -- 16 hex (08 §3.6)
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
  cost_inr         numeric(12,4),                   -- unused since migration 0002
  cost_usd_low     numeric(14,8),                   -- added by 0002: lower and upper limit (SD-49)
  cost_usd_high    numeric(14,8),
  latency_ms       int,
  at               timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT cost_usd_range CHECK ((cost_usd_low IS NULL) = (cost_usd_high IS NULL)
                                   AND cost_usd_low <= cost_usd_high)   -- added by 0002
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
  updated_at               timestamptz NOT NULL DEFAULT now()
  -- its state: §1.11. Unused columns of the earlier poller, still in the table: id_prefix, cursor_seq,
  -- cursor_page, baseline_started_at, baseline_completed_at, last_full_sweep_at, sweep_page,
  -- sweep_cycle_started_at, sweep_cycle_new_found, cursor_trusted, clean_full_cycles, force_full_sweep, last_total
);

CREATE TABLE rate_key (key_label text PRIMARY KEY, blocked_until timestamptz);
CREATE TABLE rate_window (
  key_label     text NOT NULL,
  window_start  timestamptz NOT NULL,               -- date_trunc('minute', now())
  used          int NOT NULL DEFAULT 0,
  used_by_class int[] NOT NULL DEFAULT '{0,0,0,0}', -- P0..P3, for dashboards
  PRIMARY KEY (key_label, window_start)
);

CREATE TABLE pincode_cache (                       -- keyed per tenant since 0004 (domain-1)
  pincode      text NOT NULL,                       -- not linked to a person
  valid        boolean NOT NULL,
  serviceable  boolean NOT NULL,
  checked_at   timestamptz NOT NULL,
  tenant_ref   text NOT NULL,                       -- serviceability may differ between TMS keys
  PRIMARY KEY (tenant_ref, pincode)
);

CREATE TABLE process_heartbeat (
  process     text PRIMARY KEY,                     -- 'web:<host>:<pid>' | 'worker:<host>:<pid>'
  role        text NOT NULL CHECK (role IN ('web','worker')),
  started_at  timestamptz NOT NULL,
  last_seen   timestamptz NOT NULL,
  version     text
);

CREATE TABLE alert (
  kind        text PRIMARY KEY,                     -- §1.10
  raised_at   timestamptz NOT NULL,
  detail      jsonb NOT NULL DEFAULT '{}',          -- ids and counts only
  cleared_at  timestamptz                           -- null while active
);
```

**Eval keys** (migration `0003`, DEV-032):

```sql
CREATE TABLE eval_key (
  conversation_id text PRIMARY KEY REFERENCES conversation(id) ON DELETE CASCADE,
  key_enc         bytea NOT NULL,            -- Crypto.seal() of the grader's key
  expires_at      timestamptz NOT NULL       -- 7 days after the last eval call
);
```

`EvalKeyRepo`: `save`, `use` (returns an unexpired sealed key and moves its expiry), `delete_expired`.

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

Row models live in `app/core/records.py`, not with the repositories, because the pure decision code (`app.conversation.decide`) needs them and may not import `app.db`. Repositories return these frozen Pydantic models. Encrypted columns are decrypted only on request, through an explicit `reveal()` call, so a row can be passed around without exposing PII:

```python
class Sealed(BaseModel, frozen=True):
    blob: bytes                                       # built from the stored bytes; hidden from repr
    def reveal(self, crypto: Crypto) -> str: ...      # the only way to plaintext

class ConversationRow(BaseModel, frozen=True):
    id: str; tenant_ref: str; ndr_id: str; channel: ChannelName; flow: Flow; state: State
    understood_reason: ReasonReading | None
    mode: Mode; assigned_to: int | None; language: Language | None; version: int
    lease_token: int; draft: Sealed | None; tries: dict[str, int]; declined: tuple[str, ...]
    stop_plan: StopPlan | None; outcome: Outcome | None; outcome_reason: str | None
    needs_ops: bool; needs_ops_reason: str | None; reminder_sent_at: datetime | None
    opened_at: datetime | None; first_contact_at: datetime | None; last_inbound_at: datetime | None
    resolved_at: datetime | None; updated_at: datetime
```

`NdrRow`, `ContactRow`, `ShipmentRow`, `MessageRow`, `WriteRow`, `JobRow` and `PollStateRow` follow the same pattern, with one field per column. `records.py` also holds the write-side inputs (`NewConversation`, `ConversationChanges`, `LeaseGrant`, `NewInbound`, `NewOutbound`, `NewWrite`, `NewJob`, `NewNdr`), `StopPlan` (05 §1.5), and the delivery rank of §3.4 (`delivery_sources`, `can_advance`). A few read models used by one repository only stay in it: `BrandRow`, `UserRow`, `CustomerSessionRow` (`repos/access.py`), `ThreadRow` (`repos/chat.py`), `TimelineRow` (`repos/history.py`) and `SendContext` (`repos/outbound.py`).

### 1.9 Masked details (`app/recorder/details.py`)

```python
Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-:.]{1,64}$")]   # ids, enums, error codes
DetailValue = int | float | bool | None | Code | InstanceOf[MaskedText] | list[Code]
MaskedDetails = dict[str, DetailValue]
```

`MaskedText` can only be created by the PII masker (06 §1.3). A free-form string is therefore a type error in timeline details.

### 1.10 Timeline event types and alert kinds

`TimelineType` in `app/core/enums.py`:

`NDR_INGESTED, NDR_CLOSED_IN_TMS, CONVERSATION_OPENED, CONVERSATION_RESUMED, CONVERSATION_CLOSED, MESSAGE_IN, MESSAGE_OUT, MESSAGE_DELIVERY, MESSAGE_BLOCKED, LLM_CALL, INTENT, REASON_READ, VALIDATION_FAILED, CONFIRM_REQUESTED, CONFIRMED, WRITE_REQUESTED, WRITE_REFUSED, WRITE_ATTEMPT, WRITE_CONFIRMED, WRITE_REPLAYED, WRITE_REJECTED, WRITE_RECONCILED, WRITE_FAILED, REMINDER_SENT, HANDED_OVER, TAKEOVER, HANDBACK, OPTED_OUT, ABUSE_FLAGGED, GUARDRAIL_TRIPPED, OPS_RESOLVED`

`AlertKind` in the same file, shown on the console:

`feed_order_violation, feed_closures_held, feed_read_failing, ndr_reopened, feed_items_parked, feed_id_pattern_changed, feed_count_mismatch, sweep_cycle_overrun, worker_stale, writes_failed, jobs_dead, lease_lost, tms_auth_failed, tms_schema_mismatch, tms_validation_mismatch, tms_write_client_error, llm_misconfigured, draft_unreadable, guardrail_template_block`

### 1.11 Feed records and ingestion state

**Migration `0006`:** `ndr_event.ndr_seq` may be null, and feed records that cannot be used have a table.

```sql
CREATE TABLE feed_item_parked (
  tenant_ref     text NOT NULL,
  item_key       bytea NOT NULL,          -- Crypto.lookup_hash of the ndr_id, or of the whole record without one
  ndr_id         text,                    -- only when it is a Code (§1.9)
  reason         text NOT NULL,           -- path of the bad field, or 'store_failed'; never a value
  payload_enc    bytea NOT NULL,          -- the record, sealed
  first_seen_at  timestamptz NOT NULL,
  last_seen_at   timestamptz NOT NULL,
  PRIMARY KEY (tenant_ref, item_key)
);
```

**Migration `0007`:** the state of the poller (03). Its one-time `UPDATE` marks the rows of the earlier poller, because a row without a mark is never judged closed.

```sql
ALTER TABLE ndr_event ADD COLUMN feed_sweep_id int;            -- last sweep that saw it open; null: never seen by the poller
UPDATE ndr_event SET feed_sweep_id = 0;                        -- rows of the earlier poller: judged by the first load

ALTER TABLE poll_state
  ADD COLUMN open_total             int,
  ADD COLUMN sweep_id               int NOT NULL DEFAULT 0,    -- 1 is the first load
  ADD COLUMN next_page              int,                       -- null: no sweep runs; 0: all pages read
  ADD COLUMN first_page             int,
  ADD COLUMN sweep_started_at       timestamptz,
  ADD COLUMN sweep_closed_total     int,                       -- closed total of the TMS when it started
  ADD COLUMN sweep_doubt            boolean NOT NULL DEFAULT false,
  ADD COLUMN sweep_lookups          int NOT NULL DEFAULT 0,
  ADD COLUMN closed_total_base      int NOT NULL DEFAULT 0,    -- closed total at the start of the last believed sweep
  ADD COLUMN last_sweep_started_at  timestamptz,
  ADD COLUMN last_sweep_ended_at    timestamptz,
  ADD COLUMN load_completed_at      timestamptz,               -- new versus backlog line (T14)
  ADD COLUMN last_tail_at           timestamptz,               -- last good tail poll
  ADD COLUMN catchup_since          timestamptz,               -- null: no catch-up is waiting
  ADD COLUMN closed_marker          text[] NOT NULL DEFAULT '{}';
```

- The state has its own columns, because an old worker still running during a deploy reads and writes the earlier ones. Row models ignore columns they do not know (§1.8).
- The earlier columns and `ndr_seq` can be dropped by a later migration `0008`, once no process runs a version from before `0006`: those versions read `ndr_seq` in both the web and the worker process.
- `feed_sweep_id` has no index, so marking a page rewrites no index entries.
- `ParkedItemRepo` (`repos/ingestion.py`): `key` (the `item_key` of a record), `known`, `park`, `remove`, `seen_since` (the count and the first 20 NDR IDs).
- `PollStateRepo` (`repos/ingestion.py`): `get` (defaults when there is no row yet), `lock` (creates the row and locks it) and `update(**values)`.
- `Tx.savepoint()` wraps one record: an error in it undoes only that record. `ROW_REFUSED` (`app/db/errors.py`) names the errors where PostgreSQL refused the values, as opposed to a lost connection.
- `feed_id_pattern_changed` stays in the enum but is no longer raised; `0006` clears it. The same goes for `feed_count_mismatch` in `0007`. `0007` also clears a `tms_schema_mismatch` about a whole feed page, which one record can no longer cause.

## 2. Method signatures

### 2.1 Repositories (`app/db/repos/`)

Every method takes `tx: Tx` as its first argument. Only the methods that matter for the invariants are listed. The rest are plain CRUD.

Inserts that can hit a unique index use `INSERT … ON CONFLICT DO NOTHING RETURNING …` and return `None` on a conflict, instead of raising. A raised unique violation would abort the caller's transaction; `None` keeps it usable, and the caller decides what to do.

Messages are always returned ordered by `(created_at, id)`. ULIDs made in the same millisecond have no order, so the id alone would not keep replies in send order.

```python
class ConversationRepo:                                  # repos/conversations.py
    async def get(self, tx, conversation_id: str) -> ConversationRow: ...           # raises NotFound
    async def get_active_for_ndr(self, tx, tenant_ref: str, ndr_id: str) -> ConversationRow | None: ...
    async def insert(self, tx, row: NewConversation) -> ConversationRow | None: ...  # None: NDR already has an active one
    # used only by app.conversation (I4):
    async def try_acquire_lease(self, tx, conversation_id: str, owner: str, ttl_s: float) -> LeaseGrant | None: ...
    async def commit_fenced(self, tx, conversation_id: str, lease: LeaseGrant, changes: ConversationChanges) -> int: ...
        """UPDATE ... WHERE id=$1 AND lease_owner=$2 AND lease_token=$3. Returns the new version.
        Raises FencingLost when no row matches."""
    async def release_lease(self, tx, conversation_id: str, lease: LeaseGrant) -> None: ...   # no-op if no longer ours
    # console operations that do not need the lease (10 §3.4):
    async def set_mode(self, tx, conversation_id: str, *, expected_version: int | None, mode: Mode,
                       assigned_to: int | None, allow_from_user: int | None) -> int | None: ...
        """None when refused. expected_version None skips the version check; allow_from_user None
        lets anyone change a human-mode conversation (an ops lead)."""
    # timestamps that are not conversation state:
    async def record_inbound_at(self, tx, conversation_id: str, at: datetime) -> None: ...
    async def record_message_at(self, tx, conversation_id: str) -> None: ...
    async def set_first_contact_at(self, tx, conversation_id: str, at: datetime) -> bool: ...   # first time only
    # reads:
    async def list_page(self, tx, f: ConversationFilter, ...) -> ...: ...    # console list (10 §3.4)
        """The reason_code filter finds the TMS value as sent, one of our codes in another spelling
        (07 §3.5), and what the code was understood as."""
    async def list_for_contact(self, tx, tenant_ref: str, phone_hash: bytes) -> list[ConversationRow]: ...

class ContactRepo:                                       # repos/contacts.py
    async def upsert(self, tx, tenant_ref: str, phone: str, name: str,
                     preferred_language: str | None) -> ContactRow: ...   # none given: the known one stays
    async def get(self, tx, contact_id: str) -> ContactRow: ...
    async def set_opted_out(self, tx, contact_id: str) -> bool: ...    # True when it changed
    async def get_fresh_opt_out(self, tx, contact_id: str) -> bool: ...   # the gate's fresh read (I3)

class MessageRepo:                                       # repos/messages.py
    async def insert_inbound(self, tx, m: NewInbound) -> MessageRow | None: ...   # None on duplicate external_id
    async def insert_outbound(self, tx, m: NewOutbound) -> MessageRow: ...        # delivery='queued'
    async def get(self, tx, message_id: str) -> MessageRow: ...
    async def get_by_external_id(self, tx, channel: str, external_id: str) -> MessageRow | None: ...
    async def mark_sent(self, tx, message_id: str, external_id: str | None, delivery: str) -> bool: ...
    async def mark_blocked(self, tx, message_id: str, reason: str) -> bool: ...
    async def mark_failed(self, tx, message_id: str, error: str) -> bool: ...
    async def mark_processed(self, tx, message_id: str) -> bool: ...              # inbound, first time only
    async def apply_status(self, tx, channel: str, external_id: str, status: DeliveryStatus,
                           error: str | None) -> MessageRow | None: ...           # forward only, §3.4
    async def mark_delivered(self, tx, conversation_id: str, message_ids: Sequence[str], at: datetime) -> list[MessageRow]: ...
    async def mark_read(self, tx, conversation_id: str, up_to_message_id: str, at: datetime) -> list[MessageRow]: ...
    async def take_awaiting_pickup(self, tx, conversation_id: str) -> list[MessageRow]: ...  # FOR UPDATE, then delivered
    async def stale_queued(self, tx, older_than_s: float = 60) -> list[MessageRow]: ...     # maintenance (04 §3.5)
    # plus reads for the chat, console and turn guards: list_for_conversation, list_visible, recent_visible,
    # unread_count, has_inbound_since, has_sent_kind, stop_confirm_sent_to_contact

class ShipmentRepo:  ensure, get, lock (FOR UPDATE, 08 §3.1), set_status          # repos/shipments.py
class NdrRepo:       upsert(…, mark=None, at=None), get, get_many, mark_closed(…, at),
                     set_handled_by_us(…, handled=True),
                     seen, seen_open, unseen, any_seen_by                          # 03 §3.4, §3.6, §3.7
class WriteRepo:     # repos/write.py, imported only by app.writeback (I5); 08 §2
class JobRepo:       # repos/jobs.py; 04 §2
class OutboundRepo:  context(tx, conversation_id, *, lock=False) -> SendContext; lock_message; anything_exchanged   # 09 §3.3
class ChatRepo:      threads, owns                                                 # 10 §3.5
class EvalKeyRepo:   save, use, delete_expired                                     # §1.6, 02 §3.7
class TimelineRepo:  knows_awb, list_for_awb, list_for_conversation   # read only: the Recorder writes
class CostRepo:      totals(tx, conversation_ids) -> dict[str, CostRange | None]
class MetricsRepo:   summary, outcomes, costs                                      # 10 §3.6
class PurgeRepo:     # repos/purge.py, used only by app.jobs.purge (§3.6)
class PollStateRepo  (repos/ingestion.py); RateRepo, PincodeCacheRepo, AlertRepo, HeartbeatRepo (repos/ops.py);
      BrandRepo, UserRepo, SessionRepo (repos/access.py)
```

### 2.2 Recorder (`app/recorder/recorder.py`)

```python
class Recorder:
    """The only writer of timeline_event, cost_record and pg_notify (Arch §3)."""
    async def timeline(self, tx: Tx, *, tenant_ref: str, awb: str, type: TimelineType,
                       source: Source, details: Mapping[str, Any] | None = None, ndr_id: str | None = None,
                       conversation_id: str | None = None, write_id: str | None = None) -> None: ...
        """details are checked against MaskedDetails (§3.3); raises UnmaskedDetail."""
    async def cost(self, tx: Tx, *, conversation_id: str, units: Mapping[str, int | str], cost: CostRange,
                   latency_ms: int | None) -> None: ...
        """Always component 'llm'. ``cost`` is in US dollars, from the model's pricing module (06 §3.6)."""
    async def notify(self, tx: Tx, event: ChangeEvent) -> None: ...
        """SELECT pg_notify(event.channel, event.payload()). PostgreSQL delivers it only if tx commits,
        so this is 'after commit' (T11)."""
    async def raise_alert(self, tx: Tx, kind: AlertKind, detail: Mapping[str, int | str] | None = None) -> None: ...
        """Notifies alert.raised only when the alert was not already active."""
    async def clear_alert(self, tx: Tx, kind: AlertKind) -> None: ...   # notifies alert.cleared when it changed
```

NOTIFY events (`app/recorder/events.py`) carry ids and status only, never PII. Each type names its channel:

| Event | Channel | Payload |
|---|---|---|
| `ConversationUpdated` | `rescue_events` | `{type: "conversation.updated", conversation_id, state?, mode?}` |
| `MessageCreated` | `rescue_events` | `{type: "message.created", conversation_id, message_id}` |
| `WriteUpdated` | `rescue_events` | `{type: "write.updated", conversation_id, write_id, status}` |
| `AlertChanged` | `rescue_events` | `{type: "alert.raised" \| "alert.cleared", kind}` |
| `ChatMessageEvent` | `chat_events` | `{contact_key, conversation_id, message_id}`; `contact_key` is the first 16 hex characters of the phone hash |
| `JobReady` | `job_ready` | the job kind (04 §3.2) |
| `PollHint` | `poll_hint` | empty (03 §3.9) |
| `BrandConfigChanged` | `brand_config` | the brand name (07 §3.4) |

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

`ConversationChanges` is a partial update. Only the columns it sets are written. `mode` and `assigned_to` are **never** in it, so a takeover that lands mid-turn is not overwritten (Arch §4.4).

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

The rank is `queued 0 < sent 1 < delivered 2 < read 3`. `failed` applies only while the current status is `queued` or `sent`. A status update applies only if its rank is higher than the current one. Duplicate or out-of-order receipts are therefore harmless (09 §3.4).

### 3.5 Priced cost (SD-49)

- Each model's pricing module turns the token counts into a `CostRange` in US dollars (06 §3.6).
- Messages cost nothing on the web chat, so there is no message component (SD-16).
- Migration `0002` priced the calls recorded before it from their stored token counts. A row without a price has null in both columns, and any total that includes it is null.

### 3.6 Raw PII purge (SD-26, SD-48)

`python -m app.cli purge-raw-pii --before YYYY-MM-DD [--apply]` runs `app.jobs.purge.Purger`. The SQL is in `app/db/repos/purge.py`, used by nothing else. The command is run by hand; it is not a job.

- `--before` is required, read as midnight IST, and must not be in the future. Its value is the pilot end plus 30 days (SD-26); the pilot end date is open (README §10, R-01).
- Without `--apply` it is a **dry run**: every transaction is rolled back, so the printed counts show exactly what would change and nothing changes.
- A conversation is **stale** when it was resolved or last updated before the date. A stale conversation is **skipped as busy** while a turn holds its lease or a write on our own key is still `pending` or `sent`, because its payload would otherwise be masked before the TMS got it. The busy count is reported.
- Work is done in batches of 1,000 rows, one transaction a batch, in id order:
  1. **Conversations.** Messages are masked with the PII masker (06 §3.4), told the contact's name, phone, the NDR and draft address, and the address as the general opener shows it (SD-59). The template values in `content.params` are dropped from every message, because they repeat what the text says. A conversation about an address (address flow, an address write, or an address in the draft) loses **all** its message text, replaced by `[purged]`, because free address text cannot be masked reliably. Address write payloads are re-sealed with each field replaced by `[address]`, `[landmark]`, `[city]` or `[pincode]`. The draft is cleared.
  2. **Messages from unknown senders** (no conversation) older than the date: text replaced by `[purged]`.
  3. **NDRs** whose conversations are all stale, or which have none and were last seen before the date: the address is re-sealed with placeholders, and the courier remark is masked. So is the reason code, unless it is one of ours (`known_reason`, 07 §3.5), because the TMS accepts any text there.
  4. **Feed records that could not be used** (§1.11), last seen before the date: deleted.
  5. **Contacts** created before the date whose NDRs are all stale: name and phone re-sealed as `[purged]`. The phone hash and the opt-out flag stay, so a purged opted-out contact is still suppressed.
- Kept: the timeline, outcomes, cost records, phone hashes and opt-outs. Running it twice changes nothing the second time: placeholders from an earlier run are recognised and skipped.
- An unreadable ciphertext (`CryptoError`, for example a wrong key) stops the run, and the batch in hand is rolled back.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Fencing token mismatch | `commit_fenced` updates 0 rows | Raise `FencingLost`. The caller rolls back, including any outbox rows, and raises alert `lease_lost` with the conversation id. | The turn's effects are dropped. The job runs again and decides afresh. |
| Conflict on `write_action_ledger_l1` | `WriteRepo.insert` returns `None` (`ON CONFLICT DO NOTHING`) | Write-back re-reads and applies L5 or refuses as duplicate (08 §3.1) | None |
| Conflict on `conversation_one_active_per_ndr` | `ConversationRepo.insert` returns `None` | Ingestion: ignore. Eval start: re-read and return the existing conversation (T16). | None |
| Unknown or unmasked timeline detail | Pydantic strict validation | `UnmaskedDetail`, transaction rolled back, error logged with the detail **key** only | The action fails loudly in tests and is visible in logs |
| Update or delete on the timeline | Trigger | Exception. It is a bug. | — |
| Decrypt fails | `CryptoError` (wrong key, corrupt blob) | Never fall back to the raw blob. Conversation engine: start a fresh draft, log `turn.draft_unreadable` and raise alert `draft_unreadable` (05 §4). Console detail: an unreadable draft is shown as an empty draft; any other unreadable column fails the request with 500 `INTERNAL`. Purge: the run stops (§3.6). | Desk sees an empty draft, or an error for that conversation |
| Database unavailable | `asyncpg` connection errors, raised as `DatabaseUnavailable` by `app/db/pool.py` | Web returns 503 `DB_UNAVAILABLE`. The worker's loops back off, capped at 30 s (04 §3.2). `/readyz` fails. | Console and chat unavailable. A customer's message gets an error, and the chat screen offers a retry with the same `client_message_id`. |

## 5. Dependencies

- PostgreSQL 18. Extensions: none.
- `asyncpg`, `pydantic` v2, `cryptography` (AES-GCM, HKDF), `python-ulid`.
- Internal: `app.core` only.

## 6. Test plan

**Unit**
- `Crypto`: seal and open round trip; tampered blob raises; `lookup_hash` is stable for one key and differs between keys; phone normalisation (`+91 98765 43210`, `09876543210` and `9876543210` give one hash).
- `MaskedDetails`: rejects a plain `str`, accepts `Code`, `MaskedText` and numbers; rejects a `Code` with a space.
- Delivery rank: every pair of statuses in both orders.
- Cost pricing: the low and high bound of each price, and cache-hit tokens (06 §6). A call with no usage writes no cost row.

**Integration** (real PostgreSQL 18, a throwaway database per test session created on the server named by `TEST_DATABASE_ADMIN_URL`; `scripts/test-integration.sh` points it at the project cluster on port 5433. Migrations applied.)
- L1 index: two concurrent inserts of an active `reattempt` for one NDR; exactly one returns a row. A `rejected` row does not block a new `pending` row.
- One active conversation per NDR; a `CLOSED` row does not block.
- Lease: acquire twice gives `None` the second time; acquire after expiry increments the token; `commit_fenced` with an old token raises `FencingLost`; a takeover (`set_mode`) between acquire and commit is preserved after the commit.
- Timeline trigger rejects `UPDATE` and `DELETE`.
- `pg_notify` inside a rolled-back transaction is never received by a listener.
- Purge: after `purge-raw-pii`, no message `text` or `content`, reason code, courier remark or `*_enc` column of an affected row contains a PII canary value, our own reason codes are unchanged, timeline rows are unchanged, and a purged opted-out contact is still blocked by the gate.
- Migrations: apply from empty, then re-run, which must do nothing.
- Any text as preferred language is kept, and an empty one replaces nothing. The reason filter finds the raw value, another spelling and the understood reason.
