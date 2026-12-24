# LLD 03: Ingestion

Implements HLD §3.1 (F1 stages 1–4 and 7), §4.3 (TMS webhook receiver), ARCHITECTURE.md §6 (cursor poll, count check, order check, rolling sweep), T14 (new versus backlog) and T15 (full sweep on first boot only). Runs in the worker process.

## 1. Data structures

```python
@dataclass(frozen=True)
class IdPattern:
    prefix: str                         # learned at baseline (§3.2)
    def seq(self, ndr_id: str) -> int | None: ...     # None: the id does not match

@dataclass
class TickReport:
    pages_read: int; new_ndrs: int; max_total: int | None
    order_violation: bool; pattern_violation: bool; count_mismatch: bool

class SweepMode(StrEnum): ROLLING = "rolling"; FULL = "full"

@dataclass(frozen=True)
class UpsertResult:
    inserted: list[NdrRow]              # first seen in this call
    seen: list[str]                     # every ndr_id on the page
```

State is in `poll_state` (01 §1.6). The class below holds no state that a restart would lose.

## 2. Method signatures

```python
class Poller:
    """One task in the worker. Owns the poller advisory lock for its lifetime (Arch, HLD §2.3)."""
    def __init__(self, db, tms: TmsClient, upsert: NdrUpserter, jobs: JobQueue, recorder: Recorder,
                 clock: Clock, settings: Settings) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...
    async def cursor_tick(self) -> TickReport: ...
    async def sweep_step(self) -> TickReport: ...      # reads one page of the current sweep cycle
    async def baseline(self) -> None: ...               # first boot only (T15)
    def hint(self) -> None: ...                         # webhook or NOTIFY poll_hint: run cursor_tick soon

class NdrUpserter:
    async def upsert_page(self, tx, tenant_ref: str, page: NdrPage, pattern: IdPattern,
                          baseline_done: bool) -> UpsertResult: ...
    async def mark_closed(self, tx, tenant_ref: str, ndr_id: str, *, source: Literal["feed","lookup","write"]) -> bool: ...

class FeedChecks:     # pure functions
    @staticmethod
    def learn_prefix(ids: Sequence[str]) -> str: ...
    @staticmethod
    def order_violation(page_ids: Sequence[str], cursor_seq: int, known: set[str], pattern: IdPattern) -> bool: ...
    @staticmethod
    def count_mismatch(total: int, known_open: int) -> bool: ...

# app/api/tms_webhook.py
async def tms_webhook(request: Request) -> Response: ...      # 202, see §3.7
```

## 3. Algorithms

### 3.1 Main loop

```text
run(stop):
  conn = dedicated connection
  loop until stop:
    if not holding lock: holding = SELECT pg_try_advisory_lock(hashtext('ndr-poller'))
    if not holding: sleep 15 s; continue                 # another worker is the poller
    if poll_state.baseline_completed_at is null: baseline(); continue
    now = clock.now()
    if hint pending and last_tick_at < now - 5 s, or now >= next_tick_at:   # POLL_INTERVAL, 60 s
        cursor_tick(); next_tick_at = now + POLL_INTERVAL
    elif now >= next_sweep_at:
        sweep_step(); next_sweep_at = now + sweep_interval()
    sleep until min(next_tick_at, next_sweep_at), woken early by hint()
```

Holding the lock on a dedicated connection makes a single poller survive overlapping deploys: if that connection drops, PostgreSQL releases the lock and another worker takes over on its next try.

Running the cursor poll and the sweep in one sequential loop means they never compete with each other. The limiter's priority classes (P1 for the cursor, P2 for the sweep) still decide their share of the budget against writes.

### 3.2 Id pattern and sequence number

`learn_prefix(ids)`: take the longest common prefix of the page's ids, then strip any trailing digits from it.

`seq(id)`: if `id` starts with `prefix` and the rest is all digits, return that rest as an integer. Otherwise return None.

Why this works even when the tenant part of the id ends in digits: those digits are then constant, and they fold into the number as a fixed leading part `D`. The id is `prefix + D + n`, with `n` zero-padded to width `w`. For a fixed `w` the order is the order of `n`. When `w` grows by one, `D·10^(w+1) + n' ≥ 10·D·10^w > D·10^w + (10^w − 1)` for any `D ≥ 1`, so the order still holds. If `D` is empty the number is just `n`. Numbers are compared as integers, never as strings (Arch §6).

### 3.3 Cursor tick (class P1)

```text
cursor_tick():
  st = poll_state
  start = max(1, st.cursor_page - 1)                        # "plus one page back"
  for page in iter_pages('open', start, priority=P1, deadline_per_page=20 s):
    with tx:
      res = upsert.upsert_page(tx, tenant, page, pattern, baseline_done=True)
      checks on the page (§3.4)
      if the cursor's own id is on this page: st.cursor_page = page.page
      st.cursor_seq = max(st.cursor_seq, max seq on page)
      enqueue first_contact for res.inserted (§3.6)
  if no page read had an id with seq <= cursor_seq and start > 1:
      # the cursor item moved earlier than one page back (many NDRs left the feed)
      walk back one page at a time from start - 1 until a page's first id has seq <= cursor_seq, or page 1
  count check with the last page's total (§3.4)
  save poll_state
```

At pilot scale this is about 2 requests a tick (HLD §5.3).

### 3.4 Feed checks

| Check | Rule | Action |
|---|---|---|
| Id pattern | Any id where `pattern.seq(id)` is None | Alert `feed_id_pattern_changed`. Set `cursor_trusted = false` and `force_full_sweep = true`. At the next full sweep, relearn the prefix from page 1. |
| Order | Any id with `seq < cursor_seq` that we have **not** stored | Alert `feed_order_violation`. Set `cursor_trusted = false`, `clean_full_cycles = 0`, `force_full_sweep = true`. |
| Count | `page.total > known_open`, where `known_open = count(ndr_event WHERE tenant_ref = ours AND tms_status = 'open')` after this tick's upserts | Set `force_full_sweep = true`. No alert on the first occurrence, because a new NDR can arrive between page reads. Alert `feed_count_mismatch` [LLD] if it fires on 3 ticks in a row. |

`known_open` can be higher than `total` when NDRs closed without us seeing it yet. That is not a trigger. Closure detection (§3.5) catches up.

### 3.5 Rolling sweep and closure detection (class P2)

A sweep **cycle** reads pages 1 to the last page of the open feed, one page per `sweep_step`.

```text
sweep_interval():
  pages = ceil((st.last_total or 50) / 50)
  mode = FULL if (st.force_full_sweep or not st.cursor_trusted) else ROLLING
  if mode == FULL: return 0            # as fast as the P2 ceiling allows
  return SWEEP_TARGET_CYCLE / pages    # 15 min / 40 pages ≈ 22 s per page at pilot scale

sweep_step():
  if st.sweep_page == 1: st.sweep_cycle_started_at = now; st.sweep_cycle_new_found = 0
  page = tms.list_ndr('open', st.sweep_page, priority=P2, deadline=20 s)
  with tx:
    res = upsert_page(...)          # sets last_seen_open_at = now for every id on the page
    st.sweep_cycle_new_found += len(res.inserted)
    enqueue first_contact for res.inserted
  st.last_total = page.total
  st.sweep_page = page.next_page or 1
  if page.next_page is None: end_of_cycle()

end_of_cycle():
  candidates = open NDRs of ours with last_seen_open_at < sweep_cycle_started_at,
               excluding those whose conversation is already CLOSED
  for each candidate (oldest first, at most 20 per cycle [LLD]):
      item = tms.find_ndr(awb, priority=P2)           # page shifts can skip an item, so confirm by lookup
      if item is None or item.status == 'closed': mark_closed(source='lookup') and enqueue ndr_closed job (04)
  if mode was FULL:
      st.last_full_sweep_at = now; st.force_full_sweep = false
      if st.sweep_cycle_new_found == 0: st.clean_full_cycles += 1 else st.clean_full_cycles = 0
      if not st.cursor_trusted and st.clean_full_cycles >= 3:       # "several runs in a row" [Arch §6]
          st.cursor_trusted = true; clear alerts feed_order_violation and feed_id_pattern_changed
  if now - sweep_cycle_started_at > 2 × SWEEP_TARGET_CYCLE: raise alert sweep_cycle_overrun   [Prop]
  else clear sweep_cycle_overrun
```

While the cursor is not trusted, the cursor tick still runs: it costs little and still finds NDRs at the end of the feed.

### 3.6 Upsert a page (one transaction)

For each item in `page.data`:
1. `seq = pattern.seq(item.ndr_id)`. If it is None, skip the item and report a pattern violation.
2. `INSERT INTO shipment … ON CONFLICT DO NOTHING`.
3. `INSERT INTO ndr_event (…) VALUES (…) ON CONFLICT (tenant_ref, ndr_id) DO UPDATE SET last_seen_open_at = now() RETURNING (xmax = 0) AS inserted`. NDR facts are never overwritten after the first insert.
4. For an inserted row:
   - Upsert the contact: `ContactRepo.upsert(tenant, normalise(phone), name, preferred_language)`.
   - Seal the address. Set `first_contact_deadline = attempted_at + 30 min`, `is_new = baseline_done` (T14).
   - Timeline `NDR_INGESTED`, source `ingestion`, details `{reason_code, attempt_no, brand}`.
   - Create the conversation (`state NEW`, `channel = settings.live_channel`, `flow = initial_flow(reason_code, courier_remark)` from 05 §3.1). If the insert hits `conversation_one_active_per_ndr`, skip it.
   - Enqueue `first_contact` (04 §1.1) with `priority = 2` if `is_new`, else `4`, `sort_at = first_contact_deadline`, `dedupe_key = first_contact:<conversation_id>`.

A failure rolls the whole page back. The next tick reads the page again, and the dedupe makes that safe (HLD §3.1 stage 3).

### 3.7 Baseline (first boot, T15)

```text
baseline():
  st.baseline_started_at = now
  page 1 (P2): learn prefix, store st.id_prefix
  for every page (P2): upsert_page(baseline_done = False)      # backlog: is_new = false
  st.cursor_seq = max seq seen; st.cursor_page = last page
  st.baseline_completed_at = now; st.last_full_sweep_at = now
```

If the worker restarts in the middle, the baseline runs again from page 1. That is safe because of the dedupe. NDRs that arrive during the 1.5–2 minutes of the baseline are labelled backlog. This is accepted in T14.

### 3.8 NDR closed (interrupt 7)

`mark_closed` sets `tms_status = 'closed'` and `closed_seen_at`. The `ndr_closed` job calls `TurnService.on_ndr_closed` (05 §3.10), which decides between closing with `closed_in_tms` and reconciling an in-flight write.

Write-back also calls `mark_closed(source='write')` after a confirmed `reattempt` or `rto`, because those leave the open feed [Obs]. Address and prepaid writes leave the NDR open (SD-10, SD-11). For them only `handled_by_us = true` is set.

### 3.9 TMS webhook receiver

```text
POST /api/tms/webhook:
  read the body, max 64 kB; parse JSON or ignore it
  log event "tms.webhook" with extra {event: body.get('type') as Code, ndr_id: body.get('ndr_id') as Code}
  NOTIFY poll_hint
  return 202
```

It never creates an NDR (polling is the source of truth [Arch]). Authentication is unknown (Q10). It accepts any caller, and the worst an attacker can do is make us poll a few seconds earlier, which the 5-second debounce in §3.1 limits.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Lock held by another worker | `pg_try_advisory_lock` returns false | Skip. Retry every 15 s. | None |
| TMS 5xx after read retries, or a deadline | `TmsUnavailable`, `TmsDeadline` | Abandon the tick or sweep step. The next one starts from the same saved state. | First contact may be one tick later |
| 429 | Handled inside the client (02) | Waits, sharing `blocked_until` | — |
| Our key rejected | `TmsAuthError` | Alert `tms_auth_failed`. Back off 5 min. | No new NDRs until fixed |
| Page body invalid | `TmsProtocolError` | Skip the page in this tick. Alert `tms_schema_mismatch`. | — |
| Item with a bad id | `seq` is None | Skip the item, pattern alert, forced full sweep (§3.4) | Found once the prefix is relearned |
| Database error during an upsert | asyncpg exception | Page transaction rolls back. The tick ends. The next tick re-reads. | — |
| Cursor item moved further back than one page | §3.3 walk-back | Extra P1 reads, bounded by the page count | — |
| Sweep falls behind | Cycle time > 2 × target | Alert `sweep_cycle_overrun` (HLD §5.3 says the sweep is the first thing to break at 10x) | Ops sees the alert |
| Worker dies | Heartbeat stale | Alert `worker_stale` from the web process (04 §3.6) | — |

## 5. Dependencies

- Internal: `app.tms` (`TmsClient` with our own key), `app.db.repos` (`PollStateRepo`, `NdrRepo`, `ContactRepo`, `ConversationRepo`), `app.jobs.queue`, `app.recorder`, `app.conversation.flows.initial_flow`.
- Configuration: `POLL_INTERVAL` (60 s), `SWEEP_TARGET_CYCLE` (15 min).

## 6. Test plan

**Unit**
- `learn_prefix` and `seq`: `NDRSAMPLE00001…00050` gives the prefix `NDRSAMPLE`. A tenant part with digits (`NDRA43100001`) still orders correctly across a width change (`…99999` → `…100000`). An id with another prefix gives None.
- `order_violation`: an unseen id below the cursor is true; a known id below the cursor is false.
- `sweep_interval`: 40 pages and 15 min give 22.5 s; force or untrusted gives 0.

**Integration** (fake TMS feed and PostgreSQL)
- First boot: 2,000 NDRs are all stored with `is_new = false`, then `baseline_completed_at` is set; an NDR added afterwards is `is_new = true` and its `first_contact` job has priority 2.
- Restart: no full sweep on the second start; the cursor tick reads 2 pages.
- Page shift: 60 NDRs leave the feed between ticks; the walk-back finds the cursor and no NDR is missed.
- Order violation: the fake inserts a new NDR with a low id in the middle of the feed; the next tick raises the alert and the NDR is stored after one full sweep; after 3 clean full cycles the cursor is trusted again and the alert clears.
- Count mismatch: an NDR the cursor can't see (low id), with `total` one higher; a full sweep is forced.
- Closure: the fake closes an NDR outside our writes; within one cycle it is confirmed by `find_ndr` and an `ndr_closed` job exists. An NDR that only moved pages is not closed.
- Two workers: only one holds the lock and polls; kill its connection and the other takes over within 15 s.
- Webhook: `POST /api/tms/webhook` with any JSON returns 202 and leads to a cursor tick within 5 s; ten hints in one second lead to one tick.
- Budget: over 30 minutes of the fake at pilot scale, P1 and P2 together use at most 20 requests in any minute, and the sweep cycle completes in 15 ± 2 minutes.
