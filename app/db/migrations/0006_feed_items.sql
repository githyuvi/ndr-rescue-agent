-- Reading the feed record by record (LLD 01 section 1.11).

-- An NDR id has no order and no pattern. The column is no longer written.
ALTER TABLE ndr_event ALTER COLUMN ndr_seq DROP NOT NULL;

-- Feed records we cannot use, such as one without a valid phone number.
CREATE TABLE feed_item_parked (
  tenant_ref     text NOT NULL,
  item_key       bytea NOT NULL,       -- keyed hash of the ndr_id, or of the whole record without one
  ndr_id         text,                 -- only when it could be read
  reason         text NOT NULL,        -- path of the bad field, or 'store_failed'; never a value
  payload_enc    bytea NOT NULL,       -- the record as received
  first_seen_at  timestamptz NOT NULL,
  last_seen_at   timestamptz NOT NULL,
  PRIMARY KEY (tenant_ref, item_key)
);

-- No longer raised, so nothing would clear it.
UPDATE alert SET cleared_at = now() WHERE kind = 'feed_id_pattern_changed' AND cleared_at IS NULL;
