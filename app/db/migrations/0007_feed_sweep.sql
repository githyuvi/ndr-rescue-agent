-- State of the new poller: first load, tail poll, sweep and catch-up (LLD 01 section 1.11).

ALTER TABLE ndr_event ADD COLUMN feed_sweep_id int;   -- last sweep that saw it open; null: never seen by the poller
UPDATE ndr_event SET feed_sweep_id = 0;               -- rows of the earlier poller: judged by the first load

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

-- No longer raised, so nothing would clear them. The second one was about whole feed pages, which
-- can no longer fail over one record.
UPDATE alert SET cleared_at = now() WHERE cleared_at IS NULL AND
  (kind = 'feed_count_mismatch' OR (kind = 'tms_schema_mismatch' AND detail->>'model' = 'NdrPage'));
