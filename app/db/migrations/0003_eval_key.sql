-- Graders' TMS keys, encrypted, so an eval conversation survives a restart of the web process.
CREATE TABLE eval_key (
  conversation_id text PRIMARY KEY REFERENCES conversation(id) ON DELETE CASCADE,
  key_enc         bytea NOT NULL,            -- Crypto.seal() of the key
  expires_at      timestamptz NOT NULL       -- 7 days after the last eval call
);
