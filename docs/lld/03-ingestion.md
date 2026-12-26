# LLD 03: Ingestion

Implements ARCHITECTURE.md §4.1 steps 1 and 2, §6.1 (cursor poll, count check, order check, rolling sweep), T22, T14 (new versus backlog) and T15 (full sweep on first boot only). Runs in the worker process. Code: `app/ingestion/` (`checks.py`, `poller.py`, `upsert.py`) and `app/api/tms_webhook.py`.

## 1. Data structures

```python
# app/ingestion/checks.py (pure)
PER_PAGE = 50

@dataclass(frozen=True)
class IdPattern:
    prefix: str                         # learned at baseline (§3.2)
    def seq(self, ndr_id: str) -> int | None: ...     # None: the id does not match

# app/ingestion/poller.py
@dataclass
class TickReport:
    pages_read: int = 0; new_ndrs: int = 0; max_total: int | None = None
    order_violation: bool = False; pattern_violation: bool = False; count_mismatch: bool = False

class SweepMode(StrEnum): ROLLING = "rolling"; FULL = "full"
def mode_of(state: PollStateRow) -> SweepMode: ...   # FULL if force_full_sweep or not cursor_trusted

# app/ingestion/upsert.py
@dataclass
class UpsertResult:
    inserted: list[str]                 # ndr ids first seen in this call
    seen: list[str]                     # every ndr id on the page
    bad_ids: list[str]                  # skipped: not the learned pattern
    unusable: list[str]                 # skipped: no usable phone number
```

State is in `poll_state` (01 §1.6). The poller works on a mutable copy of that row and saves it after every page, so a restart loses nothing but the in-memory timers and the count of unusable NDRs (§3.4).

Constants (`poller.py`, `upsert.py`):

| Name | Value | Use |
|---|---|---|
| `LOCK_RETRY_S` | 15 s | Retry the poller lock |
| `HINT_GAP` | 5 s | Minimum gap between hinted ticks |
| `AUTH_BACKOFF_S` | 300 s | After `TmsAuthError` |
| `ERROR_BACKOFF_S` | 15 s | After any other failure |
| `MIN_SWEEP_RETRY` | 5 s | Lower bound for the next sweep page after a back-off |
| `PAGE_DEADLINE_S` | 20 s | Cursor, sweep and lookup reads |
| `BASELINE_DEADLINE_S` | 90 s | Baseline pages, which may wait for the next minute of the P2 ceiling |
| `CLOSURE_LOOKUPS` | 20 | Closure candidates looked up per cycle |
| `MISMATCH_TICKS_TO_ALERT` | 3 | Count mismatches in a row before the alert |
| `CLEAN_CYCLES_TO_TRUST` | 3 | Clean full cycles before the cursor is trusted again |
| `FIRST_CONTACT_WITHIN` | 30 min | `first_contact_deadline = attempted_at + 30 min` |
| `PRIORITY_NEW`, `PRIORITY_BACKLOG` | 2, 4 | `first_contact` job priority (04 §1.1) |
| `FIRST_CONTACT_ATTEMPTS` | 6 | `max_attempts` of a `first_contact` job |
| `NDR_CLOSED_PRIORITY` | 3 | `ndr_closed` job priority |

## 2. Method signatures

```python
class Poller:
    """One task in the worker. Owns the poller advisory lock for its lifetime (Arch §2.2)."""
    def __init__(self, db: Database, tms: TmsClient, upsert: NdrUpserter, recorder: Recorder,
                 clock: Clock, settings: Settings) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...   # loops step() until stop; then close()
    async def step(self) -> float: ...                      # one piece of due work; seconds until the next
    async def cursor_tick(self) -> TickReport: ...
    async def sweep_step(self) -> TickReport: ...           # reads one page of the current sweep cycle
    async def baseline(self) -> None: ...                   # first boot only (T15)
    def hint(self) -> None: ...                             # NOTIFY poll_hint: run cursor_tick soon
    async def close(self) -> None: ...                      # closes the dedicated connection, freeing the lock

class NdrUpserter:
    def __init__(self, *, crypto: Crypto, recorder: Recorder, queue: JobQueue, clock: Clock,
                 brands: BrandService, settings: Settings) -> None: ...
    async def brands_for(self, page: NdrPage) -> dict[str, BrandConfig]: ...   # read before the page transaction
    async def upsert_page(self, tx, tenant_ref: str, page: NdrPage, pattern: IdPattern,
                          baseline_done: bool, brands: Mapping[str, BrandConfig]) -> UpsertResult: ...
    async def mark_closed(self, tx, tenant_ref: str, ndr_id: str) -> bool: ...
        """Closes the NDR and queues ndr_closed for its active conversation. True when it was open."""

class FeedChecks:     # pure, app/ingestion/checks.py
    @staticmethod
    def learn_prefix(ids: Sequence[str]) -> str: ...
    @staticmethod
    def order_violation(page_ids: Sequence[str], cursor_seq: int, known: set[str], pattern: IdPattern) -> bool: ...
    @staticmethod
    def count_mismatch(total: int, known_open: int) -> bool: ...

def sweep_interval(last_total: int | None, full: bool, target_cycle: timedelta) -> timedelta: ...

# app/api/tms_webhook.py
def tms_webhook_router(db: Database, recorder: Recorder) -> APIRouter: ...   # POST /api/tms/webhook, §3.9
```

## 3. Algorithms

### 3.1 Main loop

```text
run(stop):  loop step(); wait for min(delay, a hint) — until stop; then close()

step():
  if not hold_lock(): return 15 s                       # another worker is the poller
  st = load poll_state
  if st.baseline_completed_at is null: baseline(); return 0
  now = clock.now()
  if first tick, or (hint pending and now - last_tick >= 5 s), or now >= next_tick:   # POLL_INTERVAL, 60 s
      cursor_tick(); next_tick = now + POLL_INTERVAL
  elif first sweep, or now >= next_sweep:
      sweep_step(); next_sweep = now + sweep_interval(...)     # 15 s instead, if the step failed
  return seconds until the earliest of next_tick, next_sweep and (if hinted) last_tick + 5 s

  on TmsAuthError: alert tms_auth_failed; back off 300 s
  on any other TmsError or exception: log the code only; back off 15 s
  back off s: next_tick = now + max(POLL_INTERVAL, s); next_sweep = now + max(5 s, s)

hold_lock():
  if the dedicated connection fails `SELECT 1`: close it (the lock went with it)
  if no connection: open one, LISTEN poll_hint on it (→ hint())
  if not holding: holding = SELECT pg_try_advisory_lock(hashtext('ndr-poller'))
```

Holding the lock on a dedicated connection makes a single poller survive overlapping deploys: if that connection drops, PostgreSQL releases the lock and another worker takes over on its next try.

Running the cursor poll and the sweep in one sequential loop means they never compete with each other. A failing sweep page waits on its own back-off and never pushes the cursor tick back. The limiter's priority classes (P1 for the cursor, P2 for the sweep) still decide their share of the budget against writes. The first successful tick or baseline clears `tms_auth_failed`.

The worker starts the poller only when `TMS_API_KEY` is set. Without it the worker logs `worker.ingestion_off` and still runs jobs, so an eval-only deployment works.

### 3.2 Id pattern and sequence number

`learn_prefix(ids)`: take the longest common prefix of the page's ids, then strip any trailing digits from it. It is learned from the first page that has ids, and stored in `poll_state.id_prefix`.

`seq(id)`: if `id` starts with `prefix` and the rest is 1 to 18 digits (it is stored as `bigint`), return that rest as an integer. Otherwise return None.

Why this works even when the tenant part of the id ends in digits: those digits are then constant, and they fold into the number as a fixed leading part `D`. The id is `prefix + D + n`, with `n` zero-padded to width `w`. For a fixed `w` the order is the order of `n`. When `w` grows by one, `D·10^(w+1) + n' ≥ 10·D·10^w > D·10^w + (10^w − 1)` for any `D ≥ 1`, so the order still holds. If `D` is empty the number is just `n`. Numbers are compared as integers, never as strings.

**Relearning.** While the cursor is not trusted, sweep page 1 relearns the prefix from its ids. The new prefix is taken only if it differs and every id on that page fits it; `cursor_seq` is then reset to 0, because numbers of the old pattern do not compare with the new ones. Ids stored under the old prefix stay as they are (README §10, ingestion-1).

### 3.3 Cursor tick (class P1)

```text
cursor_tick():
  st = poll_state; before = st.cursor_seq or 0
  start = max(1, (st.cursor_page or 1) - 1)               # "plus one page back"
  read pages from start, following next_page (P1, 20 s a page); for each page read:
    store it (§3.6, with the order check against `before`)
    seqs = the page's sequence numbers
    if max(seqs) >= cursor_seq: cursor_seq, cursor_page = max(seqs), this page
    elif `before` is on this page: cursor_page = this page
  an unreadable page (TmsProtocolError) is skipped; the walk goes on while page × 50 < last_total
  walk back: from start - 1 down to page 1, while no page read had a seq <= `before`
     # the cursor item moved further back than one page (many NDRs left the feed)
  if the cursor item was not found: cursor_page = min(cursor_page, last page that had data)
  in one transaction: count check (§3.4) with the last total; save poll_state
```

At pilot scale this is about 2 requests a tick.

### 3.4 Feed checks

They run on every stored page: cursor pages and sweep pages, not the baseline.

| Check | Rule | Action |
|---|---|---|
| Id pattern | Any id where `pattern.seq(id)` is None | The item is skipped. Alert `feed_id_pattern_changed` with the count of items. Force a full sweep, set `cursor_trusted = false` and `clean_full_cycles = 0`. The cycle does not count as clean. |
| Order | Any id with `seq < cursor_seq` (the value before this tick) that we have **not** stored | Alert `feed_order_violation`. Force a full sweep, set `cursor_trusted = false` and `clean_full_cycles = 0`. |
| Count | `total > known_open`, where `known_open` = open NDRs of ours in `ndr_event` after this tick's upserts, plus the NDRs this process skipped as unusable | Force a full sweep. No alert on the first occurrence, because a new NDR can arrive between page reads. Alert `feed_count_mismatch` with `{total, known_open}` once it fires on 3 ticks in a row. A tick without a mismatch clears it. |

**Forcing a full sweep** sets `force_full_sweep = true`. If the sweep was rolling until then, it also restarts at page 1, so the full sweep covers every page.

`known_open` can be higher than `total` when NDRs closed without us seeing it yet. That is not a trigger. Closure detection (§3.5) catches up.

### 3.5 Rolling sweep and closure detection (class P2)

A sweep **cycle** reads pages 1 to the last page of the open feed, one page per `sweep_step`.

```text
sweep_interval(last_total, full, target):
  if full: return 0                       # as fast as the P2 ceiling allows
  pages = max(1, ceil((last_total or 50) / 50))
  return target / pages                   # 15 min / 40 pages = 22.5 s per page at pilot scale

sweep_step():
  page = list_ndr('open', st.sweep_page, P2, 20 s)
  if unreadable: move to the next page (or to 1 after the last), save; at the wrap run end_of_cycle(); return
  if this is page 1:
      sweep_cycle_new_found = 0; sweep_cycle_started_at = database now()
      if not cursor_trusted: relearn the prefix (§3.2)
  st.last_total = page.total; st.sweep_page = page.next_page or 1
  store the page (§3.6, order check against cursor_seq)   # sets last_seen_open_at for every known id
  if page.next_page is None and the store did not just force a full sweep: end_of_cycle()

end_of_cycle():
  confirm closures (below)
  in one transaction, with database now():
    if the mode is FULL:
        last_full_sweep_at = now; force_full_sweep = false
        clean_full_cycles = clean_full_cycles + 1 if sweep_cycle_new_found == 0 else 0
        if not cursor_trusted and clean_full_cycles >= 3:          # several clean runs in a row
            cursor_trusted = true; clear alerts feed_order_violation and feed_id_pattern_changed
    if now - sweep_cycle_started_at > 2 × SWEEP_TARGET_CYCLE: raise alert sweep_cycle_overrun
    else clear sweep_cycle_overrun
    save poll_state

confirm closures:
  candidates = NdrRepo.sweep_candidates: open NDRs of ours not seen open since the cycle started,
               excluding those whose conversation is CLOSED; oldest first (never-seen first), at most 20
  for each: item = find_ndr(awb, P2, 20 s)          # page shifts can skip an item, so confirm by lookup
      if item is None, or it is another NDR id, or item.status == 'closed': upserter.mark_closed (§3.8)
      else: touch_open (last_seen_open_at = now), so it is not looked up again at once
      on a TmsError: stop; the rest are candidates again next cycle
```

While the cursor is not trusted, the cursor tick still runs: it costs little and still finds NDRs at the end of the feed.

The closure check leaves out NDRs whose conversation is `CLOSED`. Such an NDR therefore keeps `tms_status = 'open'` in `ndr_event` (unless our own `reattempt` or `rto` write closed it) and is counted in `known_open`, which must match the TMS feed's total. `tms_status` stays a mirror of the TMS; closing the conversation sets `handled_by_us = true` instead, and an open-NDR count for people is `tms_status = 'open' AND NOT handled_by_us` (SD-55).

### 3.6 Store a page (one transaction)

`Poller._store` learns the prefix if none is stored yet, reads the brand configs for the page (`brands_for`, before the transaction, because the brand service opens its own), then in one transaction: the order check (§3.4), `upsert_page`, the pattern-violation handling, and saving `poll_state`.

`upsert_page`:
1. `known = existing_ids(page ids)`; `touch_open(known)` sets `last_seen_open_at = now()`.
2. For each item: `seq = pattern.seq(item.ndr_id)`. If it is None, add it to `bad_ids` and skip it. If it is known, skip it.
3. For a new item:
   - Upsert the contact: `ContactRepo.upsert(tenant, phone, name, preferred_language)`. A phone number that cannot be normalised (README §5) raises `ValueError` before any SQL. The item goes to `unusable`, is logged as `ingestion.unusable_phone` with the NDR id, and is skipped. It is not handled, and it is left out of the count check so one bad record does not force sweeps for ever.
   - `ShipmentRepo.ensure` (`INSERT … ON CONFLICT DO NOTHING`).
   - `NdrRepo.upsert`: `INSERT INTO ndr_event (…) ON CONFLICT (tenant_ref, ndr_id) DO UPDATE SET last_seen_open_at = … RETURNING (xmax = 0)`. NDR facts are never overwritten after the first insert. The address `{line1, city, pincode}` is sealed. `first_contact_deadline = attempted_at + 30 min`, `is_new = baseline_done` (T14).
   - Timeline `NDR_INGESTED`, source `ingestion`, details `{attempt_no, reason_code}`.
   - Create the conversation: `state NEW`, `channel = settings.live_channel`, `(flow, draft) = initial_flow(reason_code, courier_remark, brand)` (05 §3.1), the draft sealed. If the NDR already has an active conversation (`insert` returns None), skip the rest.
   - Enqueue `first_contact` (04 §1.1): priority 2 if `is_new`, else 4; `due_at = now`; `sort_at = first_contact_deadline`; `dedupe_key = first_contact:<conversation_id>`; `max_attempts = 6`.

A failure rolls the whole page back. The next tick reads the page again, and the dedupe makes that safe.

### 3.7 Baseline (first boot, T15)

```text
baseline():
  st.baseline_started_at = now; st.sweep_page = 1
  for every page from 1, following next_page (P2, 90 s a page):
      store it with baseline_done = False                # backlog: is_new = false; no order check
      an unreadable page is skipped (the sweep reads it later); an unreadable page 1 fails the baseline
  st.cursor_seq = highest seq seen; st.cursor_page = last page that had data
  st.baseline_completed_at = st.last_full_sweep_at = now; save
```

If the worker restarts in the middle, the baseline runs again from page 1. That is safe because of the dedupe. NDRs that arrive during the 1.5–2 minutes of the baseline are labelled backlog. This is accepted in T14.

### 3.8 NDR closed in the TMS

`NdrUpserter.mark_closed` sets `tms_status = 'closed'` and `closed_seen_at` (`NdrRepo.mark_closed`, only if it was open). If the NDR has an active conversation, it enqueues `ndr_closed` (priority 3, due now, `dedupe_key = ndr_closed:<conversation_id>`). The handler calls `TurnService.on_ndr_closed` (05 §3.10), which decides between closing with `closed_in_tms` and reconciling an in-flight write.

Write-back also closes the NDR when it settles an applied `reattempt` or `rto` (08 §3.3), because those leave the open feed [Obs]. It calls `NdrRepo.mark_closed` directly, with no `ndr_closed` job: write-back has already told the conversation. An applied `reattempt`, `address` or `payment_mode` write sets `handled_by_us = true`, and so does every close of the conversation but `closed_in_tms` (SD-55). Address and prepaid writes leave the NDR open (SD-10, SD-11).

### 3.9 TMS webhook receiver

```text
POST /api/tms/webhook:
  read the body as a stream, stopping past 64 kB; parse JSON or ignore it
  log "tms.webhook" with extra {event: body.type, ndr_id: body.ndr_id}, each only if it is a Code (01 §1.9)
  NOTIFY poll_hint (through the Recorder)
  return 202
```

The poller listens for `poll_hint` on its lock connection. The webhook never creates an NDR (polling is the source of truth [Arch]). The TMS webhook has no authentication scheme to verify (Q10), so any caller is accepted. The worst a caller can do is make us poll a few seconds earlier, which the 5-second gap in §3.1 limits.

### 3.10 Time budget to first contact (Arch §9.1)

| Step | Worst case |
|---|---|
| The NDR shows up in the feed after the failed attempt | Unknown (H7) |
| The cursor poll finds it | 60 s, plus 60 s more if P1 has to wait for the next minute |
| The job is claimed, the opener built and posted | About 3 s |
| **Total** | **About 3 minutes**, or about 16 if only the rolling sweep finds it. Delivery then waits for the customer to open the chat (SD-44). |

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Lock held by another worker | `pg_try_advisory_lock` returns false | Skip. Retry every 15 s. | None |
| Lock connection lost | `SELECT 1` fails on it | Close it; the next step reconnects and tries the lock again | Another worker may take over |
| TMS 5xx after read retries, or a deadline | `TmsUnavailable`, `TmsDeadline` | Abandon the tick or sweep step, logged with the code. The next one starts from the saved state after 15 s. | First contact may be one tick later |
| 429 | Handled inside the client (02) | Waits, sharing `blocked_until` | — |
| Our key rejected | `TmsAuthError` | Alert `tms_auth_failed`. Back off 300 s. Cleared by the next successful tick. | No new NDRs until fixed |
| Page body invalid | `TmsProtocolError` (the client raises `tms_schema_mismatch`) | Skip that page in this tick, sweep or baseline. An unreadable first baseline page fails the baseline, which is retried. | — |
| Item with a bad id | `seq` is None | Skip the item, pattern alert, forced full sweep (§3.4) | Found once the prefix is relearned |
| Phone number that cannot be normalised | `ValueError` from the contact upsert | Skip the NDR, log `ingestion.unusable_phone`, leave it out of the count check | That NDR is not handled |
| Database error during a page | asyncpg exception | The page transaction rolls back. The step ends with a 15 s back-off, and the page is read again. | — |
| Cursor item moved further back than one page | §3.3 walk-back | Extra P1 reads, bounded by the page count | — |
| Closure lookup fails | `TmsError` | Stop the lookups for this cycle; the rest are candidates next cycle | Closure seen one cycle later |
| Sweep falls behind | Cycle time > 2 × target | Alert `sweep_cycle_overrun` (at 10x the sweep is the first thing to break, Arch §9.2) | Ops sees the alert |
| Worker dies | Heartbeat stale | Alert `worker_stale` from the web process (04 §3.6) | — |

## 5. Dependencies

- Internal: `app.tms` (`TmsClient` with our own key), `app.db.repos` (`PollStateRepo`, `NdrRepo`, `ShipmentRepo`, `ContactRepo`, `ConversationRepo`), `app.jobs.queue.JobQueue`, `app.recorder`, `app.domain.brands.BrandService`, `app.conversation.flows.initial_flow`.
- Configuration: `POLL_INTERVAL` (60 s), `SWEEP_TARGET_CYCLE` (15 min), `TMS_API_KEY` (no poller without it).

## 6. Test plan

**Unit** (`tests/unit/test_ingestion.py`)
- `learn_prefix` and `seq`: `NDRSAMPLE00001…00050` gives the prefix `NDRSAMPLE`. A tenant part with digits (`NDRA43100001`) still orders correctly across a width change (`…99999` → `…100000`). An id with another prefix gives None.
- `order_violation`: an unseen id below the cursor is true; a known id below the cursor is false.
- `count_mismatch` is only a larger total.
- `sweep_interval`: 40 pages and 15 min give 22.5 s; full gives 0.
- Webhook: any body returns 202 and only hints.

**Integration** (`tests/integration/test_ingestion.py`: fake TMS feed and PostgreSQL)
- First boot: 2,000 NDRs are all stored with `is_new = false`, then `baseline_completed_at` is set; an NDR added afterwards is `is_new = true` and its `first_contact` job has priority 2; the request budget holds.
- Restart: no full sweep on the second start; the cursor tick reads 2 pages.
- Page shift: NDRs leave the feed between ticks; the walk-back finds the cursor and no NDR is missed.
- Order violation: the fake inserts a new NDR with a low id in the middle of the feed; the next tick raises the alert and the NDR is stored after one full sweep; after 3 clean full cycles the cursor is trusted again and the alert clears.
- Count mismatch: an NDR the cursor can't see (low id), with `total` one higher; a full sweep is forced.
- An id of another pattern is skipped and alerted.
- Closure: the fake closes an NDR outside our writes; within one cycle it is confirmed by `find_ndr` and an `ndr_closed` job exists. An NDR that only moved pages is not closed.
- Two workers: only one holds the lock and polls; kill its connection and the other takes over.
- A rejected key alerts and backs off.
- Webhook: hints lead to one tick.
- The worker opens the conversations it ingests, runs until stopped, and raises and clears `worker_stale`.
- A sweep that keeps failing does not stop the cursor poll.
