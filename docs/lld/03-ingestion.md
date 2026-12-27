# LLD 03: Ingestion

Implements ARCHITECTURE.md §4.1 steps 1 and 2, §6.1, T14 (new versus backlog), T15, T22 and T32. Runs in the worker process. Code: `app/ingestion/` (`poller.py`, `store.py`, `upsert.py`) and `app/api/tms_webhook.py`.

**Facts it rests on**, confirmed by the project owner on 2026-12-26 and 2026-12-27:

| # | Fact |
|---|---|
| F1 | The feed keeps its order. The closed list has the same order, not the order of closing. |
| F2 | A new NDR is always added at the end of the open list. |
| F3 | A closed NDR leaves the open list and does not come back. |
| F4 | IDs carry no order. They are only compared for equality. |
| F5 | The open count is not fixed. It can double in a day. |
| F6 | The closed list is never purged. |

**What follows from them.** In the open list a record only ever moves towards page 1, because closures shift it up. So the open list is always read **backward**, from the last page to the first: a record that stays open cannot slip past. The closed list only gains records, so it is always read **forward** when its records matter.

**The TMS is the source of truth.** Every sign that something closed comes from the TMS: its closed total, a complete read of its open list, or a lookup. Our own count of open NDRs is never compared with the TMS total.

## 1. Data structures

State is in `poll_state`, marks in `ndr_event.feed_sweep_id`, unusable records in `feed_item_parked` (01 §1.11).

```python
# app/tms/models.py (02 §3.8)
@dataclass(frozen=True)
class BadItem:
    ndr_id: str | None        # when that field was readable
    field: str                # path of the first bad field, e.g. "customer.phone"; never a value
    raw: Any = field(repr=False)        # as received

@dataclass(frozen=True)
class FeedPage:
    items: list[NdrItem | BadItem]      # in feed order
    page: int; total: int; next_page: int | None

# app/ingestion/store.py
@dataclass
class StoreResult:
    inserted: list[str]; parked: int; reopened: list[str]
    order_broken: bool        # an unknown record stood before a known one in the same response

# app/ingestion/poller.py
@dataclass
class CatchUp:                # in memory: a restart begins the catch-up again
    phase: Literal["back", "forward"]; page: int | None     # None: the last page of the closed list
```

**Known** means the poller has seen it: a row in `ndr_event` with `feed_sweep_id` not null, or a row in `feed_item_parked`. An NDR that only the eval hooks stored has a null mark, so it is never an anchor and never judged closed.

**`feed_sweep_id`**, the mark, is the number of the last sweep in which the NDR was seen open. An NDR stored while a sweep runs gets that sweep's number, so the sweep cannot judge it.

Constants (`poller.py`; `CATCHUP_GAP` and `STORE_BATCH` in `store.py`):

| Name | Value | Use |
|---|---|---|
| `LOCK_RETRY_S` | 15 s | Retry the poller lock |
| `HINT_GAP` | 20 s | Minimum gap between tail polls caused by the webhook, which anyone can call |
| `AUTH_BACKOFF_S` | 300 s | After `TmsAuthError` |
| `RETRY`, `RETRY_SLOW` | 15 s, 60 s | After a failed read; after five in a row |
| `TAIL_DEADLINE_S` | 90 s | A tail page. Long enough to wait for the next minute, see §3.3 |
| `PAGE_DEADLINE_S` | 20 s | Every other read |
| `CLOSED_CHECK_EVERY` | 5 min | Closed total check |
| `CATCHUP_GAP` | 5 min | A longer gap between two good tail polls needs a catch-up |
| `PAGE_FAILURES` | 5 | Failed reads of one sweep page before the sweep is given up |
| `TAIL_SILENT_ALERT` | 5 min | No good tail poll for this long raises `feed_read_failing` |
| `LOOKUPS_PER_SWEEP` | 20 | Lookups when a sweep's result is in doubt |
| `STORE_BATCH` | 50 | Records per transaction after a long walk |

`FIRST_CONTACT_WITHIN`, the job priorities and `FIRST_CONTACT_ATTEMPTS` stay as they are (§3.7).

## 2. Method signatures

```python
class Poller:
    """One task in the worker. Owns the poller advisory lock for its lifetime (Arch §2.2)."""
    def __init__(self, db: Database, tms: TmsClient, store: FeedStore, recorder: Recorder,
                 clock: Clock, settings: Settings) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...   # loops step() until stop; then close()
    async def step(self) -> float: ...                      # one piece of due work; seconds until the next
    async def tail_poll(self, state: PollStateRow) -> None: ...
    async def closed_check(self, state: PollStateRow) -> None: ...
    async def catchup_step(self, state: PollStateRow) -> None: ...   # one page of the closed list
    async def sweep_step(self, state: PollStateRow) -> None: ...     # start, one page, one lookup, or finish
    def hint(self) -> None: ...                             # NOTIFY poll_hint: poll the tail soon
    async def close(self) -> None: ...

class FeedStore:                                            # app/ingestion/store.py: every state change
    """Each method is one transaction, save_tail one per batch. Those that move a sweep return False
    or None, and change nothing, when the sweep or its page is not the one the caller read (§3.8)."""
    async def state(self) -> PollStateRow: ...
    async def known(self, items) -> list[bool]: ...
    async def save_tail(self, items, *, total: int, at: datetime, first: bool) -> StoreResult: ...
                                                            # first: the first good poll of this process
    async def start_sweep(self, *, after: int, open_total: int, first_page: int, closed_total: int,
                          at: datetime, marker: Sequence[str] | None = None) -> bool: ...
    async def save_sweep_page(self, sweep_id: int, page: int, items, at: datetime) -> StoreResult | None: ...
    async def unseen(self, sweep_id: int) -> list[UnseenNdr]: ...        # open, marked by an older sweep
    async def doubt(self, sweep_id: int, *, unseen: int, closed_since: int) -> bool: ...
    async def save_lookup(self, sweep_id: int, ndr_id: str, *, closed: bool, at: datetime) -> bool: ...
    async def finish_sweep(self, sweep_id: int, *, close: Sequence[str], believed: bool,
                           at: datetime) -> bool: ...       # believed: move closed_total_base
    async def abort_sweep(self, sweep_id: int, page: int, at: datetime) -> bool: ...
    async def read_failing(self, detail: dict) -> None: ...              # the alert
    async def anchored(self, items, state: PollStateRow) -> bool: ...    # known before the gap (§3.6)
    async def save_closed_page(self, items, at: datetime) -> StoreResult: ...
    async def end_catchup(self, since: datetime) -> None: ...

class NdrUpserter:
    async def brands_for(self, items) -> dict[str, BrandConfig]: ...     # read before the transaction
    async def insert(self, tx, tenant_ref: str, item: NdrItem, *, mark: int, is_new: bool,
                     status: Literal["open", "closed"], brand: BrandConfig, at: datetime) -> bool: ...
                     # False: it existed, only its mark is set; UnusableRecord: nothing stored
    async def park(self, tx, tenant_ref: str, item: BadItem | NdrItem, *, reason: str, at: datetime) -> None: ...
    async def mark_closed(self, tx, tenant_ref: str, ndr_id: str, at: datetime) -> bool: ...

def pages_for(total: int) -> int: ...     # max(1, ceil(total / 50))
def next_minute(now: datetime) -> datetime: ...

# app/api/tms_webhook.py
def tms_webhook_router(db: Database, recorder: Recorder) -> APIRouter: ...   # POST /api/tms/webhook, §3.10
```

All times the poller stores or compares come from the worker's `Clock`, never from the database's `now()`. Only the poller writes them, so they agree with each other, and a test can run days in seconds.

## 3. Algorithms

### 3.1 Main loop

```text
step():
  if not hold_lock(): return 15 s                          # another worker is the poller
  st = store.state()
  do the first of these that is due, then return 0:
    1. tail poll       every POLL_INTERVAL (60 s), or 20 s after the last one when hinted
    2. closed check    every 5 min                         # not before the first load is done
    3. catch-up step   while st.catchup_since is set
    4. sweep step      while a sweep runs, or when one is due (§3.4)
  otherwise return the seconds until the earliest of them
```

Each step reads one page, so a sweep of any length never holds back the tail poll. The lock is an advisory lock (`ndr-poller`) on a connection of its own, so two versions of the worker cannot both poll during a deploy.

The limiter's classes set the pace: P1 (20) for the tail poll, P2 (12) for everything else. When there is no slot, the client raises `TmsNoSlot` (02 §3.8): the step is retried at the next minute and is not counted as a failure.

The worker starts the poller only when `TMS_API_KEY` is set.

### 3.2 First load

The first load is sweep number 1. It differs from a later sweep in four ways:

- Before it starts, it reads the open total, the closed total and the last page of the closed list. The IDs on that page become `closed_marker` (§3.6).
- NDRs it finds are backlog (`is_new = false`, T14).
- It is never given up: a failing page is tried again every minute.
- While it runs, the tail poll starts after the first page is stored, and does not read below the pages already loaded.

`closed_total_base` is 0 until it finishes, so NDRs from an earlier version of the poller that have closed since are closed by it too.

`load_completed_at` decides whether the load is done, not whether the table is empty. The first start after migration `0007` therefore runs one load.

### 3.3 Tail poll: new NDRs (class P1)

```text
tail_poll():
  q = pages_for(st.open_total); page = read open q
  up to 3 times, while q != pages_for(page.total):         # the list grew or shrank: drop this page
      q = pages_for(page.total); page = read open q
  pages = [page]
  while no record on pages[0] is known, and q > the lowest page allowed:     # 1, or §3.2
      q -= 1; put (read open q) before pages
  store.save_tail(records of all pages, in feed order)
```

- The page that turned out not to be the last is dropped, because using it would be half of a forward read.
- An unknown record **before** a known one breaks F2. It is stored, `feed_order_violation` is raised and a sweep is wanted.
- After a long outage the walk is long. It is stored **oldest first**, 50 records a transaction, and `last_tail_at` moves with the last batch. After a crash in between, the last stored record is the anchor and the rest is read again.
- A tail page may wait up to 90 s for a slot. With a short deadline, a walk of more than about 20 pages would run out of slots, start again and never end.
- `save_tail` sets `catchup_since = last_tail_at` when this is the first good poll since the process started, or the last one is more than 5 min old, and no catch-up is waiting (§3.6).

### 3.4 Sweep: closures (class P2)

A sweep reads the whole open list backward. What it did not see has closed.

**When.** A sweep is due when one is wanted and `SWEEP_TARGET_CYCLE` (15 min) has passed since the last one **started**, or when twice that (30 min) has passed since the last one **ended**. A given-up sweep counts as ended.

```text
start:   closed = closed total of the TMS
         store.start_sweep(first_page = pages_for(st.open_total), closed_total = closed)
page p:  items = read open p
         store.save_sweep_page(p): mark the known, insert the unknown, next_page = p - 1
             unknown before known in this response:   feed_order_violation, sweep_doubt = true
             unknown on a page below the first one:   sweep_doubt = true
finish (next_page = 0):
         unseen = open NDRs whose mark is older than this sweep
         if unseen and not sweep_doubt:
             closed = closed total of the TMS
             if len(unseen) > closed - closed_total_base:
                 sweep_doubt = true; alert feed_closures_held
         if not sweep_doubt:            close all unseen; closed_total_base = the total at the start
         elif unseen and lookups < 20:  look one up by AWB and ndr_id; TMS says closed: close it; open: mark it seen
         elif unseen:                   end; the base stays, so another sweep follows
         else:                          end; closed_total_base = the total at the start
```

**Why there is a doubt rule.** The backward read is only as good as F1 to F3 and an honest answer. Two cases would close open NDRs by mistake:

| Case | Caught by |
|---|---|
| A record is inserted into the middle during the sweep and pushes another one onto a page already read | An unknown record on a lower page |
| The TMS answers 200 with an empty or short list | More NDRs unseen than the TMS says have closed |

In doubt, nothing is closed on the sweep's word. The TMS is asked about each NDR instead, at most 20 a sweep. Each answer is saved on its own, so lookups never start over. An NDR the TMS does not know, or whose record cannot be read, counts as open.

**A page that fails.** A page is never skipped: its 50 NDRs would look closed. After five failed reads (each already retried by the client) the sweep is given up, nothing is closed, `feed_read_failing` is raised, and the next one starts after the normal wait.

### 3.5 Closed check

Every 5 min, page 1 of the closed list is read for its `total`. If it differs from `closed_total_base`, a sweep is wanted. The base is the TMS's own total at the start of the last sweep that was believed. Closures we caused ourselves count too: subtracting them would need our own bookkeeping, and costs at most one sweep every 15 min.

### 3.6 Closed-list catch-up

An NDR that opened and closed while we were not looking is only in the closed list. The catch-up stores it as closed. It runs after every start, and after any gap of more than 5 min between two good tail polls, such as a TMS outage.

```text
since = st.catchup_since                       # the last good tail poll before the gap
known here: in closed_marker, or first seen by the poller at or before `since`
back:     from the last page of the closed list towards page 1, until a page holds a known record; store nothing
forward:  from that page to the last one, page by page; store every unknown record as closed
end:      clear catchup_since
```

- NDRs stored after `since` do not count as known. The tail poll runs first after a restart, and one of its NDRs could close before the catch-up reads and hide the older ones.
- The first pass stores nothing, because reading the closed list backward can skip a record.
- A closed record that cannot be used is only logged: nobody needs to act on it.
- A failed read starts the catch-up again a minute later. `catchup_since` stays set until it succeeds.
- These NDRs get two timeline entries (`NDR_INGESTED`, `NDR_CLOSED_IN_TMS`) and **no conversation**, so nobody is messaged. The console list and the metrics start from conversations and do not show them.

### 3.7 Storing records

Each record has a savepoint of its own, so one bad record never affects the others on its page.

1. **Known:** set the mark and `last_seen_open_at` (sweep only). If it is `closed` in our table but stands in the open list, set it to open and raise `ndr_reopened`. Its conversation is not reopened.
2. **New:** contact, shipment, `ndr_event`, timeline `NDR_INGESTED`, conversation `NEW` and a `first_contact` job, as before: priority 2 when `is_new`, else 4; `sort_at` = the attempt time + 30 min; `dedupe_key = first_contact:<conversation_id>`; 6 attempts.
3. **Already stored by the eval hooks:** only the mark is set.
4. **Not usable:** parked in `feed_item_parked` with the path of the bad field. A record is parked when it fails the model, when its phone number cannot be normalised, or when the database refuses it. A sweep tries it again each time, so it is stored, and the parked row removed, once the record or our code is fixed.

`reason_code` and `preferred_language` are stored as the TMS sent them, whatever they say (SD-58); the conversation engine reads their meaning (05). In the timeline, a reason code that is not one of ours is written as `UNKNOWN`, because timeline details allow codes only.

### 3.8 Restarts and two pollers

Everything needed to go on is in `poll_state`. A sweep continues at `next_page`.

The advisory lock allows one poller. If a stalled process outlives its lock, it must not harm the next one. So every transaction of `FeedStore` locks the `poll_state` row first. One that moves a sweep compares `sweep_id` and `next_page` with what its caller read, and writes absolute values. If they differ it changes nothing, and the next step reads the state again.

### 3.9 NDR closed in the TMS

`mark_closed` sets `tms_status = 'closed'` and `closed_seen_at`. If the NDR has an active conversation, it queues `ndr_closed` (priority 3, `dedupe_key = ndr_closed:<conversation_id>`), handled by `TurnService.on_ndr_closed` (05 §3.10).

**Only the poller sets `tms_status`** (T32). Write-back sets `handled_by_us` and leaves the status alone, so the status is always what the TMS last showed. Counts for people use `tms_status = 'open' AND NOT handled_by_us` (SD-55).

### 3.10 TMS webhook receiver

```text
POST /api/tms/webhook:
  read the body as a stream, stopping past 64 kB; parse JSON or ignore it
  log "tms.webhook" with extra {event: body.type, ndr_id: body.ndr_id}, each only if it is a Code (01 §1.9)
  NOTIFY poll_hint (through the Recorder)
  return 202
```

The webhook never creates an NDR. Its authentication is unknown (Q10), so any caller is accepted; the worst one can do is make us poll every 20 s.

### 3.11 Alerts

Raised when the event happens. The first three below, and `feed_read_failing`, clear at the end of the next sweep that ran without a doubt and did not raise them again. The other two describe what a sweep saw, so its end sets or clears them.

| Alert | Raised when | Detail |
|---|---|---|
| `feed_order_violation` | An unknown record stood before a known one | page |
| `feed_closures_held` | A sweep would have closed more than the TMS says has closed | unseen, closed since |
| `ndr_reopened` | A closed NDR is in the open list again | NDR IDs |
| `feed_read_failing` | A sweep page failed five times, or no tail poll succeeded for 5 min | which read, page |
| `feed_items_parked` | A record is parked; cleared as soon as none has been seen since the last sweep began | count, up to 20 NDR IDs |
| `sweep_cycle_overrun` | A sweep took more than 30 min (twice `SWEEP_TARGET_CYCLE`). Not for the first load | minutes, pages |

`feed_id_pattern_changed` and `feed_count_mismatch` are no longer raised.

### 3.12 Expected behaviour

Simulated with a fake TMS: 8% failed reads, other calls on the same key, 20 runs of one day each.

| Open NDRs (new / closed a day) | 2,000 (400 / 100) | 4,000 (2,000 / 400) | 20,000 (4,000 / 1,000) |
|---|---|---|---|
| Lost, or closed by mistake | 0 | 0 | 0 |
| New NDR found, median / worst | 0.5 / 1.0 min | 0.5 / 1.8 min | 0.5 / 1.7 min |
| Closure noticed, median / worst | 8 / 19 min | 12 / 25 min | 40 / 112 min |
| Our requests a minute | 3.9 | 8.4 | 13.0 |
| First load | 4 min | 8 min | 38 min |

These figures come from the reference simulation. The real poller, run for three days at each size, gives about the same (phase 14, Results).

"Lost" leaves out NDRs that close during the very first load before their page is read: 12 in the 20 runs at 20,000, none at the other sizes.

It also held, with nothing lost or wrongly closed, for: 8 h of downtime, 2 h and 8 h of TMS outage, up to 200 crashes, 300 closures at once, one page failing for 30 min, records inserted in the middle, an empty answer, a shrinking closed list, reopened NDRs and two pollers without a lock.

Time to first contact: up to about 2 min to find the NDR and about 3 s to post the opener. How long an NDR takes to show up in the feed is unknown (H7), and delivery waits for the customer to open the chat (SD-44).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Lock held by another worker, or its connection lost | `pg_try_advisory_lock` is false; `SELECT 1` fails | Retry every 15 s | None |
| TMS 5xx, timeout or broken envelope on a tail page | `TmsUnavailable`, `TmsDeadline`, `TmsProtocolError` | Nothing stored; again after 15 s; alert after 5 min without a good poll | Contact later |
| The same on a sweep page | As above | Same page again after 15 s; given up after five (§3.4) | Closures noticed later |
| The same in a closed check or catch-up | As above | Again after 60 s | None |
| No rate-limit slot, or a long 429 | `TmsNoSlot` | Again at the next minute; not a failure | None |
| Our key rejected | `TmsAuthError` | Alert `tms_auth_failed`; back off 300 s; cleared by the next good poll | No new NDRs until fixed |
| One record unreadable or refused by the database | `BadItem`, `ValueError`, a data or constraint error | Parked and alerted (§3.7) | Not contacted (SD-65) |
| Connection to the database lost | Any other asyncpg error | The transaction rolls back; the step is repeated after 15 s | None |
| The sweep moved on without us | `sweep_id` or `next_page` differ under the row lock | Change nothing, read the state again (§3.8) | None |
| Sweep in doubt | §3.4 | Lookups instead of closing | Closures noticed later |
| Worker dies | Heartbeat stale | `worker_stale` from the web process (04 §3.6) | — |

## 5. Dependencies

- Internal: `app.tms` (`TmsClient` with our own key), `app.db.repos` (`PollStateRepo`, `NdrRepo`, `ParkedItemRepo`, `ShipmentRepo`, `ContactRepo`, `ConversationRepo`), `app.jobs.queue.JobQueue`, `app.recorder`, `app.domain.brands.BrandService`, `app.conversation.flows.initial_flow`.
- Configuration: `POLL_INTERVAL` (60 s), `SWEEP_TARGET_CYCLE` (15 min: the shortest time between two sweep starts), `TMS_API_KEY` (no poller without it).

## 6. Test plan

**Unit** (`tests/unit/test_ingestion.py`, stub TMS and store)
- `pages_for`; which step is due; hint gap; no slot is not a failure.
- Tail poll: one page; growth onto a new page; shrinking; an empty last page; a closure between two reads; a walk longer than one minute's slots ends.
- Doubt rule: each of the two cases, and a normal sweep with new NDRs on its first page.
- Per-record reading: unknown reason, unknown or odd language, missing ID, missing phone; the other records on the page are intact.

**Integration** (`tests/integration/test_ingestion.py`: fake TMS feed and PostgreSQL)
- First load of 2,000 stored as backlog; an NDR arriving during it is new; a restart in the middle goes on; rows of the earlier design are taken over and their closures noticed.
- A restart loads nothing again and reads the closed list once.
- Sweep closes what left the feed, also with a closed conversation and more than 20 at once.
- Empty 200 answer, middle insert and reordering close nothing open.
- Eval-only NDR: not an anchor, not closed; taken over when the feed shows it, without a second conversation.
- Opened and closed while down, and during a TMS outage without a restart: stored as closed, no conversation, no message.
- A parked record, its alert, and storing it once it is readable; the purge covers it.
- A stale sweep write changes nothing; two workers, one poller; takeover on failure.
- Write-back leaves `tms_status` alone; a booking that settled just before the closure keeps its outcome (05 §3.10).
- Webhook, rejected key, `worker_stale`, as before.

**Simulation** (`tests/integration/test_ingestion_simulation.py`): the real poller against the fake feed on a fake clock, for the cases of §3.12. A short version (600 open NDRs, a few hours) runs in CI; `scripts/test-integration.sh --full-simulation` adds whole days at up to 20,000.
