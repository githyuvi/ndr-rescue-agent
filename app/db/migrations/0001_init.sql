-- Schema of LLD 01 section 1. The statements are the LLD's own.

-- ===== 1.1 Reference and access tables =====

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

-- ===== 1.2 Contacts, shipments, NDRs =====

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

-- ===== 1.3 Conversations =====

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

-- ===== 1.4 Messages =====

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

-- ===== 1.5 Write actions (outbox) =====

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

-- ===== 1.6 Timeline, cost, jobs, poll state, rate limits, operations =====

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
