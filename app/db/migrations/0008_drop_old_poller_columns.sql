-- What only the poller before 0007 used (LLD 01 section 1.11). Versions from before 0006 cannot run
-- on the database after this. The index on ndr_seq goes with its column.

ALTER TABLE ndr_event DROP COLUMN ndr_seq;

ALTER TABLE poll_state
  DROP COLUMN id_prefix,
  DROP COLUMN cursor_seq,
  DROP COLUMN cursor_page,
  DROP COLUMN baseline_started_at,
  DROP COLUMN baseline_completed_at,
  DROP COLUMN last_full_sweep_at,
  DROP COLUMN sweep_page,
  DROP COLUMN sweep_cycle_started_at,
  DROP COLUMN sweep_cycle_new_found,
  DROP COLUMN cursor_trusted,
  DROP COLUMN clean_full_cycles,
  DROP COLUMN force_full_sweep,
  DROP COLUMN last_total;
