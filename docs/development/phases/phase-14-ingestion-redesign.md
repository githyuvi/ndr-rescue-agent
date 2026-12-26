# Phase 14: Ingestion redesign

**Status:** Approved by the project owner on 2026-12-27. Step 1 built on 2026-12-27; steps 2 to 4 not started. **Design:** ARCHITECTURE §6.1, T15, T22, T32; LLD 03 (all), LLD 01 §1.11, LLD 02 §3.8, LLD 05 §3.10, LLD 08 §3.3. **Depends on:** 09, and PR #25 (SD-58 to SD-64: the agent handles any reason code), merged.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md) (DEV-033).

## Why

- One record with an unknown reason code or language makes the whole page unreadable, so up to 50 NDRs are lost to us. Seen locally: 11 of 11 new sandbox NDRs were never stored.
- The poller expects IDs with a common prefix and rising numbers. The real feed does not have them.
- Once an NDR is missed, the poller stays in full sweeps, at about 16 requests a minute instead of 5.
- NDRs that open and close while the worker or the TMS is down are never recorded.

## Rules for every step

- The TMS is the source of truth for closures. Never use our own open count as a sign (project owner, 2026-12-27).
- Each step ends with both test suites green and can be deployed on its own. One step is one session.
- Simulated reference: `local/ingestion-sim/` (not in git, so only on the owner's machine). `poller.py` there is the design in about 230 lines; `days.py`, `stress.py`, `lies.py` and `two_pollers.py` run it. If it is gone, LLD 03 is enough to build from.

## Step 1: One bad record never blocks a page

The old poller keeps running, but stores what it used to lose.

- [x] Migration `0006` (LLD 01 §1.11). Only what this step needs; the sweep columns are `0007` in step 2
- [x] `FeedPage`, `BadItem`: strict envelope, each record on its own; reason code and language as sent; `TmsNoSlot`
- [x] `find_ndr(awb, ndr_id)`; the eval start prefers an open NDR
- [x] A savepoint per record; `feed_item_parked` with its alert; the purge covers it
- [x] The old poller accepts any ID: `ndr_seq` may be null, and an ID that does not fit the pattern is stored instead of skipped

**Tests**
- [x] Unit: a page with an unknown reason, an odd language, a missing ID and a missing phone; the other records are intact
- [x] Integration: the same page stored; the unusable ones parked and alerted; one repaired later is stored and its parked row removed
- [x] PII canary: nothing of a parked record in logs, alerts or the timeline

**Done when** the local sandbox NDRs that were skipped are stored and get their opener.

## Step 2: New poller: first load, tail poll, sweep

Replaces the cursor, the prefix rules, the count check, the forward sweep and its lookups. The rule that keeps open NDRs from being closed by mistake is part of this step, not a later one.

- [ ] Migration `0007` (LLD 01 §1.11): sweep columns, and the mark on every stored row
- [ ] `FeedStore` with the sweep state and its compare-and-set (LLD 03 §3.8)
- [ ] First load (§3.2), tail poll (§3.3), sweep with the doubt rule (§3.4), closed check (§3.5)
- [ ] One page per `step()`; times from the worker clock
- [ ] Remove `checks.py`, `sweep_candidates`, `count_open` and the old state fields from the code (the columns stay until step 4)

**Tests**
- [ ] Unit and integration tests of LLD 03 §6 for these parts
- [ ] The old ingestion tests that describe replaced behaviour are rewritten, not deleted without a counterpart; list them under Results

**Done when** a 2,000 NDR feed loads, new NDRs are found within 2 minutes, closures are noticed, and an empty answer, a middle insert and two overlapping pollers close nothing open.

## Step 3: Downtime, outages and write-back

- [ ] Catch-up after a start or a gap of more than 5 min (LLD 03 §3.6)
- [ ] Reopen on sight; the other alerts of §3.11. Nothing clears `tms_schema_mismatch` today: settle when it clears
- [ ] Write-back no longer sets `tms_status` (T32, LLD 08 §3.3)
- [ ] `on_ndr_closed` applies a settled write first, so a rescue is not recorded as `closed_in_tms` (LLD 05 §3.10)
- [ ] Webhook gap 20 s

**Tests**
- [ ] Opened and closed while down, and during an outage without a restart: stored as closed, no conversation, no message
- [ ] A crash in the middle of a load, a long tail walk, a sweep and a catch-up
- [ ] A booking confirmed just before the sweep notices the closure keeps `rescued_reattempt`

**Done when** no NDR that was open for 30 minutes or more is missing after 8 hours of downtime.

## Step 4: Proof, live check and clean-up

- [ ] `tests/integration/test_ingestion_simulation.py`: the real poller on a fake clock, for every case of LLD 03 §3.12; short in CI, full by flag
- [ ] Live check on the sandbox through `server.sh`: first load with no 429, new NDRs with odd reasons and languages found and contacted, one closure noticed, a restart, a stop of 10 minutes
- [ ] Look at whether an RTO takes an NDR off the open feed, and record it in ARCHITECTURE §6.1
- [ ] Migration `0008`: drop the old `poll_state` columns and `ndr_seq`, once no old worker runs anywhere
- [ ] Documents: remove the "not built" notes in ARCHITECTURE §6.1 and LLD 01, 02, 03, 05, 08; close DEV-033; `COST_ANALYSIS.md` §3.2; `.env.example` and README texts for `SWEEP_TARGET_CYCLE`; `DEPLOYMENT.md` (the first start after the update does one full load); usage log

## Acceptance criteria

- [ ] In the full simulation at 2,000 and 4,000 open: nothing lost that was open for 30 minutes, nothing open closed by mistake
- [ ] New NDRs found within 2 minutes, closures within 30 minutes at 4,000 open or fewer
- [ ] At most 12 requests a minute on average at 4,000 open or fewer
- [ ] A healthy feed raises no feed alert
- [ ] Both suites pass; eval harness score not lower than before

## Known limits

- An NDR that opened and closed while we were down is stored, but has no conversation, so the console list and the metrics do not show it.
- After the update, NDRs that opened **and** closed between the stop of the old worker and the first start of the new one are not recorded.
- At 20,000 open, closures are noticed after about 40 minutes (median). The next improvement would be tracking list positions (T22).
- Records we cannot use have no console entry, only an alert with their count and NDR IDs (SD-65).

## Results

### Step 1 (2026-12-27)

- `scripts/test-unit.sh`: 13121 passed, 30 frontend tests, import contracts kept. `scripts/test-integration.sh`: 209 passed.
- **Live check** on the local database and the sandbox: the 24 NDRs that had been skipped were stored and got their opener within two minutes of the start: 17 with an unknown reason, 7 that had shared a page with one. The database then held 2,021 open NDRs, the same as the TMS total, and `feed_count_mismatch` cleared itself. No sandbox record was parked, so parking is tested with the fake TMS only.
- **Changed from the plan:** migration `0006` holds only what step 1 needs. The design marked every stored row as seen by the poller in the same migration, so an NDR stored between step 1 and step 2 would have had no mark, and its closure would never have been noticed.
- The test that an ID of another pattern is skipped now tests that it is stored.
- The alert on the console says how many records are parked and names up to 20 NDR IDs (SD-65).
