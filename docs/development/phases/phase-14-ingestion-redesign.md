# Phase 14: Ingestion redesign

**Status:** Approved by the project owner on 2026-12-27. Built on 2026-12-27, except migration `0008` (step 4). **Design:** ARCHITECTURE §6.1, T15, T22, T32; LLD 03 (all), LLD 01 §1.11, LLD 02 §3.8, LLD 05 §3.10, LLD 08 §3.3. **Depends on:** 09, and PR #25 (SD-58 to SD-64: the agent handles any reason code), merged.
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

- [x] Migration `0007` (LLD 01 §1.11): sweep columns, and the mark on every stored row
- [x] `FeedStore` with the sweep state and its compare-and-set (LLD 03 §3.8)
- [x] First load (§3.2), tail poll (§3.3), sweep with the doubt rule (§3.4), closed check (§3.5)
- [x] One page per `step()`; times from the worker clock
- [x] Remove `checks.py`, `sweep_candidates`, `count_open` and the old state fields from the code (the columns stay until step 4)

**Tests**
- [x] Unit and integration tests of LLD 03 §6 for these parts
- [x] The old ingestion tests that describe replaced behaviour are rewritten, not deleted without a counterpart; list them under Results

**Done when** a 2,000 NDR feed loads, new NDRs are found within 2 minutes, closures are noticed, and an empty answer, a middle insert and two overlapping pollers close nothing open.

## Step 3: Downtime, outages and write-back

- [x] Catch-up after a start or a gap of more than 5 min (LLD 03 §3.6)
- [x] Reopen on sight; the other alerts of §3.11. `0007` clears a `tms_schema_mismatch` about a feed page, which one record can no longer cause; the others stay until someone looks, like the other engineering alerts
- [x] Write-back no longer sets `tms_status` (T32, LLD 08 §3.3)
- [x] `on_ndr_closed` applies a settled write first, so a rescue is not recorded as `closed_in_tms` (LLD 05 §3.10)
- [x] Webhook gap 20 s

**Tests**
- [x] Opened and closed while down, and during an outage without a restart: stored as closed, no conversation, no message
- [x] A crash in the middle of a load, a long tail walk, a sweep and a catch-up
- [x] A booking confirmed just before the sweep notices the closure keeps `rescued_reattempt`

**Done when** no NDR that was open for 30 minutes or more is missing after 8 hours of downtime.

## Step 4: Proof, live check and clean-up

- [x] `tests/integration/test_ingestion_simulation.py`: the real poller on a fake clock, for every case of LLD 03 §3.12; short in CI, full by flag
- [x] Live check on the sandbox through `server.sh`: first load with no 429, new NDRs with odd reasons and languages found and contacted, one closure noticed, a restart, a stop of 10 minutes
- [x] Look at whether an RTO takes an NDR off the open feed, and record it in ARCHITECTURE §6.1
- [ ] Migration `0008`: drop the old `poll_state` columns and `ndr_seq`, once no old worker runs anywhere. **Not yet:** the version on `main` reads `ndr_seq` in the web and the worker process, so this follows in a change of its own after this phase is deployed
- [x] Documents: remove the "not built" notes in ARCHITECTURE §6.1 and LLD 01, 02, 03, 05, 08; close DEV-033; `COST_ANALYSIS.md` §3.2; `.env.example` and README texts for `SWEEP_TARGET_CYCLE`; `DEPLOYMENT.md` (the first start after the update does one full load); usage log

## Acceptance criteria

- [x] In the full simulation at 2,000 and 4,000 open: nothing lost that was open for 30 minutes, nothing open closed by mistake
- [x] New NDRs found within 2 minutes, closures within 30 minutes at 4,000 open or fewer
- [x] At most 12 requests a minute on average at 4,000 open or fewer
- [x] A healthy feed raises no feed alert
- [x] Both suites pass; eval harness score not lower than before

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

### Steps 2 to 4 (2026-12-27)

- `scripts/test-unit.sh`: 13122 passed, 30 frontend tests, import contracts kept. `scripts/test-integration.sh`: 245 passed, 9 skipped (the whole simulated days, run separately). Eval harness with the stand-in: 299/300, as before.
- **Simulation with the real poller**, three days at each size (8% failed reads, other calls on the same key). Nothing lost and nothing closed by mistake:

| Open NDRs (new / closed a day) | 2,000 (400 / 100) | 4,000 (2,000 / 400) | 20,000 (4,000 / 1,000) |
|---|---|---|---|
| New NDR found, median / worst | 0.5 / 1.0 min | 0.5 / 1.0 min | 0.5 / 1.0 min |
| Closure noticed, median / worst | 9 / 19 min | 12 / 24 min | 39 / 78 min |
| Requests a minute | 4.1 | 8.5 | 13.2 |

- The fault cases of LLD 03 §3.12 pass at 4,000 open, and in a short form in CI. Crashes are also aimed at the middle of a first load, a long tail walk, a sweep and a catch-up.
- **Do the tests notice a missing rule?** The count rule, the surprise rule, giving up a sweep on a failing page, the comparison of the sweep's page, the walk back, the catch-up and the closed marker were each taken out in a copy. Each time at least one test failed; two tests had to be made stricter first. Taking out the check that the page read was really the last one fails only a unit test, because it just delays a find by a minute.
- **Live check** on the local database and the sandbox:
  - First load: 2,021 open NDRs in 3 min 14 s, the same as the TMS total, at most 13 requests a minute and no 429.
  - Three new NDRs, one with an unknown reason and one with an unknown language, were found by the next poll and got their opener a second later.
  - An RTO made outside the agent took the NDR off the open feed at once. The next sweep noticed it, 11 minutes later, and closed only that one.
  - During a stop of 12 minutes one NDR opened, and one opened and closed. Within 10 seconds of the start, the first had its opener and the second was stored as closed, with no conversation.
- **Found while building:** the catch-up compared the closed list only with our table, so NDRs that had closed before the first load and share the last page with new ones would have been stored too. The closed marker now counts there as well.
- **Changed from the design:** the state row is locked and compared, instead of a condition in every statement. A closed record that cannot be used is only logged. A lookup of an NDR the TMS does not know counts as open. The first load raises no `sweep_cycle_overrun`.

**Replaced tests** (`tests/integration/test_ingestion.py`, `tests/unit/test_ingestion.py`)

| Earlier test | Now |
|---|---|
| Baseline of 2,000 and the request budget | First load of 2,000 and the request budget |
| Restart reads two pages from the cursor | A restart loads nothing again and reads the end of the closed list |
| Pages that shift far back lose no NDR | New NDRs are found while the total stays the same or shrinks |
| A low ID in the middle; an ID the cursor cannot see; count mismatch | An insert in the middle and a reordered feed close nothing open; an ID of any form is stored |
| Closure confirmed by lookup, a moved NDR stays open | A sweep closes what has left the feed; an empty answer closes nothing |
| A sweep that keeps failing does not stop the cursor poll | A page that keeps failing ends the sweep and closes nothing; the tail poll goes on |
| Unit tests of the ID prefix and order, the count check and the sweep interval | Unit tests of the tail walk, what is due, hints and failures |
