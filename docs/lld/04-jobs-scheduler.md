# LLD 04: Jobs, timers, heartbeat and maintenance

Implements ARCHITECTURE.md §2.2 (what runs in the worker), §4.4 (timers), §8 (recovery) and T4 (guard on fire, no cancellation). The queue lives in PostgreSQL (`job`, 01 §1.6) [Arch]. Code: `app/jobs/` (`queue.py`, `runner.py`, `handlers.py`, `maintenance.py`, `heartbeat.py`, `monitor.py`) and `app/db/repos/jobs.py`.

## 1. Data structures

### 1.1 Job kinds

| Kind | Created by | Priority | Due | Handler calls | Guard on fire | Max attempts | Dedupe key |
|---|---|---|---|---|---|---|---|
| `process_inbound` | Inbound router, for a web chat message (09 §3.5) | 0 | now | `TurnService.handle_inbound` | Message not processed yet (05 §3.3) | 8 | `inbound:<message_id>` |
| `send_message` | Gate, after a retryable send error (09 §3.3); the stale-message sweep (§3.5) | 0 | now + 2 s; now for the sweep | `OutboundGate.send(message_id)` | Message still `queued` (the gate returns at once otherwise) | 6 | `send:<message_id>` |
| `write_settled` | Write-back, in the transaction that settles a write on our own key (08 §3.3) | 1 | now for a background write; now + 90 s for an inline one | `TurnService.on_write_settled` | Conversation still `WRITING` or `STOPPING` | 8 | `write_settled:<write_id>` |
| `stop_plan` | STOP turn (05 §3.6), not for eval conversations | 1 | now; again 30 s later while the plan is in flight | `TurnService.advance_stop_plan` | `state = STOPPING` (05 §3.6) | 30 | `stop_plan:<conversation_id>` |
| `write_retry` | Write-back (08 §3.2), and write recovery (§3.5) | 1 | first attempt + 1, 5, 15, 60 min | `WriteBack.resume(write_id)` | Write still unsettled (08 §3.4) | 2 per round | `write_retry:<write_id>:<round>` |
| `first_contact` | Ingestion (03 §3.6) | 2 new, 4 backlog | now, `sort_at` = first-contact deadline | `TurnService.start` | `state = NEW` and agent mode (05 §3.2) | 6 | `first_contact:<conversation_id>` |
| `ndr_closed` | Ingestion (03 §3.8) | 3 | now | `TurnService.on_ndr_closed` | Conversation not `CLOSED` or `STOPPING` | 8 | `ndr_closed:<conversation_id>` |
| `reminder` | `TurnService.start`, with the opener (D2) | 3 | opener commit + `NO_REPLY_REMINDER_DELAY` (12 h), or `EVAL_NO_REPLY_DELAY` (5 min) for eval [SD-12, T17] | `TurnService.on_timer("reminder")` | §3.3 | 6 | `reminder:<conversation_id>` |
| `reminder` or `handover` after a reply (SD-78) | A turn that leaves a question open (05 §3.5) | 3 | the turn + the same delays | `TurnService.on_timer(kind, message_id)` | §3.3 | 6 | `<kind>:<conversation_id>:<message_id>` |
| `handover` | The reminder turn | 3 | reminder + `NO_REPLY_HANDOVER_DELAY` (12 h), or the eval delay | `TurnService.on_timer("handover")` | §3.3 | 6 | `handover:<conversation_id>` |

Lower numbers run first, among the kinds a runner slot's lane may claim (§3.2). Inside one priority, jobs run in `sort_at` order, then by id. `sort_at` is `due_at` unless the creator sets it. For `first_contact` that is "new NDRs first, then by deadline" [Arch §4.1].

### 1.2 Python types

```python
class JobKind(StrEnum): PROCESS_INBOUND; SEND_MESSAGE; WRITE_SETTLED; STOP_PLAN; WRITE_RETRY
                        FIRST_CONTACT; NDR_CLOSED; REMINDER; HANDOVER      # app/core/enums.py

@dataclass(frozen=True)          # app/core/records.py
class NewJob:
    kind: JobKind; priority: int; due_at: datetime; sort_at: datetime | None = None
    conversation_id: str | None = None; write_id: str | None = None; message_id: str | None = None
    dedupe_key: str | None = None; max_attempts: int = 8

class Requeue(Exception):        # app/jobs/queue.py
    """Raised by a handler to run again later without counting an attempt (for example, lease busy)."""
    def __init__(self, delay_s: float) -> None: ...

class Handler(Protocol):         # app/jobs/runner.py
    async def __call__(self, job: JobRow) -> None: ...   # returns normally = done

class NoHandler(Exception): ...  # a kind nobody registered: retried, then dead with an alert
```

## 2. Method signatures

```python
class JobRepo:                   # app/db/repos/jobs.py
    async def insert(self, tx, job: NewJob) -> int | None: ...   # None: an active job has the dedupe_key
    async def claim(self, tx, worker_id: str, lock_s: float = 90, *, only=None, exclude=()) -> JobRow | None: ...   # adds the attempt
    async def backlog(self, tx, waited_s: float) -> dict[str, tuple[int, float]]: ...   # kind -> (count, oldest wait s), §3.6
    async def kill_exhausted(self, tx) -> list[JobRow]: ...      # lost their worker with no attempt left
    async def complete(self, tx, job_id: int, worker_id: str) -> bool: ...
    async def fail(self, tx, job_id: int, worker_id: str, *, delay_s: float, last_error: str) -> JobRow | None: ...
    async def requeue(self, tx, job_id: int, worker_id: str, delay_s: float) -> bool: ...   # takes the attempt back
    async def delete_done(self, tx, older_than_days: int = 7) -> int: ...
    async def died_since(self, tx, hours: int = 24) -> int: ...
    async def count_dead(self, tx, dedupe_key: str) -> int: ...

class JobQueue:                  # app/jobs/queue.py
    def __init__(self, db: Database, recorder: Recorder, *, rng: random.Random | None = None) -> None: ...
    async def enqueue(self, tx: Tx, job: NewJob) -> int | None: ...
        """JobRepo.insert, then NOTIFY job_ready with the kind (heard after the commit)."""
    async def claim(self, worker_id: str, lock_s: float = 90, *, only: Collection[str] | None = None,
                    exclude: Collection[str] = ()) -> JobRow | None: ...
        """In one transaction: kill exhausted jobs (alerting each), then claim a job of the lane's kinds."""
    async def complete(self, job: JobRow) -> None: ...
    async def fail(self, job: JobRow, error: BaseException) -> None: ...   # backoff, or dead + jobs_dead
    async def requeue(self, job: JobRow, delay_s: float) -> None: ...

def job_backoff(attempts: int, rng: random.Random) -> float: ...   # §3.2
def error_label(error: BaseException) -> str: ...                  # "ClassName:CODE" or "ClassName"

class JobRunner:                 # app/jobs/runner.py
    def __init__(self, queue: JobQueue, handlers: Mapping[JobKind, Handler], *, concurrency: int = 8,
                 timeout_s: float = 75, poll_s: float = 1) -> None: ...   # timeout_s must be below the lock
    async def run(self, stop: asyncio.Event) -> None: ...   # returns once stop is set and handlers finished
    async def run_one(self, lane: Lane = ANY) -> bool: ...  # claim and run one due job of the lane; False if none

@dataclass(frozen=True)          # app/jobs/runner.py
class Lane:
    name: str; only: frozenset[JobKind] | None = None; exclude: frozenset[JobKind] = frozenset()
def lanes_for(concurrency: int) -> list[Lane]: ...    # §3.2

# app/jobs/handlers.py: the worker builds one dict[JobKind, Handler]
def register_write_handlers(handlers, *, db, writeback, listener) -> None: ...   # write_retry, write_settled
def register_send_handler(handlers, *, gate) -> None: ...                         # send_message
def register_conversation_handlers(handlers, *, turns, clock) -> None: ...        # the six turn kinds
def stale_send_sweep(db, queue, clock, *, recorder=None) -> Sweep: ...            # §3.5

class Heartbeat:                 # app/jobs/heartbeat.py
    def __init__(self, db: Database, clock: Clock, *, interval_s: float = 15) -> None: ...
    async def run(self, role: Literal["web", "worker"], stop: asyncio.Event) -> None: ...

class WorkerMonitor:             # app/jobs/monitor.py, in the web process
    def __init__(self, db, recorder, clock, *, interval_s: float = 30, stale_after_s: float = 60) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...

class Maintenance:               # app/jobs/maintenance.py, in the worker
    def __init__(self, db, recorder, writeback: WriteBack, *, extra: Sequence[Sweep] = (),
                 interval_s: float = 600) -> None: ...
    async def run_once(self) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...   # once at start-up, then every 10 min
def housekeeping_sweep(db, clock) -> Sweep: ...              # §3.7
```

## 3. Algorithms

### 3.1 Claim

```sql
-- kill_exhausted, in the same transaction first:
UPDATE job SET status = 'dead', finished_at = now(), locked_by = NULL, locked_until = NULL
 WHERE status = 'running' AND locked_until < now() AND attempts >= max_attempts RETURNING *;

-- claim:
UPDATE job SET status = 'running', locked_by = $1, attempts = attempts + 1,
               locked_until = now() + make_interval(secs => $2)
 WHERE id = (
   SELECT id FROM job
    WHERE ((status = 'queued' AND due_at <= now())
       OR (status = 'running' AND locked_until < now() AND attempts < max_attempts))  -- a worker died mid-job
      AND ($3::text[] IS NULL OR kind = ANY($3)) AND NOT (kind = ANY($4))              -- the slot's lane
    ORDER BY priority, sort_at, id
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING *;
```

`claim` adds the attempt, so the count survives a crash: a job that crashes the process every time still reaches `max_attempts`, and `kill_exhausted` then marks it `dead` and raises `jobs_dead` for it. `requeue` takes the attempt back. `complete`, `fail` and `requeue` only act while the job is still `running` and locked by this worker.

### 3.2 Runner loop

```text
run(stop):
  LISTEN job_ready on a dedicated connection (wakes the slots)
  start `concurrency` slot tasks (WORKER_CONCURRENCY, 8), one per lane of lanes_for(concurrency):
    loop until stop:
      clear the wake flag                           # before the claim, so a NOTIFY during it is not lost
      try: ran = run_one(lane); pause = 1 s
      except (the database is away): log job.runner_error; wait pause; pause = min(2 × pause, 30 s)
      if not ran: wait for a NOTIFY or 1 s, whichever comes first     # fallback poll

run_one(lane):
  job = queue.claim(worker_id, only=lane.only, exclude=lane.exclude)   # worker_id = "<pid>-<random hex>"
  if job is None: return False
  try:   await asyncio.wait_for(handlers[job.kind](job), timeout=75 s)  # below the 90 s lock; NoHandler if missing
  except Requeue as r: queue.requeue(job, r.delay_s)
  except Exception as e: queue.fail(job, e)
  else:  queue.complete(job)
  return True

queue.fail(job, e):
  log job.failed {job_id, kind, attempt, code = error_label(e)}
  due_at = now + job_backoff(attempts); last_error = error_label(e)
  status = dead if attempts >= max_attempts else queued; if dead: alert jobs_dead {kind, job_id}

job_backoff(attempts) = uniform(c/2, c), c = min(300 s, 2^min(attempts, 16) s)
```

**Lanes** (`lanes_for`). With one priority order for every slot, a busy kind takes them all: customer replies (0) can keep every slot from first contacts (2), and write retries (1), which wait in the TMS rate limiter for up to a minute, can hold every slot at the TMS's pace. So each slot has a lane:

| Lane | Slots of 8 | May claim |
|---|---|---|
| `follow_up` | 1 | only `first_contact`, `ndr_closed`, `reminder`, `handover` |
| `any` | `concurrency // 4` (2) | every kind |
| `general` | the rest (5) | every kind but `write_retry` |

Inside a lane the claim order is unchanged. Below 4 slots every slot is `any`. A NOTIFY wakes all slots; a slot that cannot claim the new kind goes back to waiting, and the 1 s poll covers the slot that can.

Each handler is idempotent and checks its guard first. A job that runs twice (after a crash, or after a lock expires while the handler is still running) therefore does no harm. Writes are covered by idempotency keys and the ledger. Messages are at least once (T19).

The handlers (`app/jobs/handlers.py`):

| Kind | Handler |
|---|---|
| `write_retry` | `writeback.resume(job.write_id)` |
| `write_settled` | Reads the conversation; calls `turns.on_write_settled` only if it is `WRITING` or `STOPPING` |
| `send_message` | `gate.send(job.message_id)`; a `Deferred` result raises `SendDeferred`, so the job backs off and tries again |
| `process_inbound`, `first_contact`, `stop_plan` | The matching `TurnService` call with a 60 s deadline |
| `ndr_closed`, `reminder`, `handover` | `turns.on_ndr_closed`, `turns.on_timer("reminder")`, `turns.on_timer("handover")` |

For every turn kind, `ConversationBusy` becomes `Requeue(1 s)`. `stop_plan` raises `Requeue(30 s)` while the conversation is still `STOPPING` after the call, because the opt-out is still in flight.

### 3.3 Reminder and handover guards

Read fresh under the conversation lease, in `TurnService.on_timer`:

```text
silent = conversation.last_inbound_at is null and mode = agent       # the customer has never written

reminder guard (all must hold):
  silent
  state = OPENED
  reminder_sent_at is null
  contact not opted out
  an opener message has delivery sent, delivered or read              # D2: armed at commit
→ action: post the `reminder` template to the chat (09), state REMINDED,
          set reminder_sent_at, enqueue handover

handover guard:
  silent and state = REMINDED
→ action: HANDED_OVER, outcome handed_over (no_reply), needs_ops (no_reply), timeline HANDED_OVER,
          no TMS write [Req], no customer message (D3)
```

**After a reply** (SD-78). A reply that leaves a question open arms a timer for the customer's last message: the job carries its `message_id`, and its dedupe key ends in it.

```text
both: state in (COLLECTING, CONFIRMING), mode agent, contact not opted out,
      and the job's message_id is still the customer's last message
reminder (reminder_sent_at is null):
→ action: post `reminder` with the open question again, set reminder_sent_at, enqueue handover;
          the state does not change, so a "yes" answers the question
handover (reminder_sent_at is set):
→ action: as the handover above
```

A chat gets at most one reminder. When the customer replies, nothing is cancelled. The guards simply fail when the jobs fire (T4).

### 3.4 Delay chosen per conversation (T17)

`TurnService._timer_job` picks the delay:

| Conversation | Reminder | Handover |
|---|---|---|
| `channel = eval` | `EVAL_NO_REPLY_DELAY` (5 min) | `EVAL_NO_REPLY_DELAY` (5 min) |
| any other | `NO_REPLY_REMINDER_DELAY` (12 h) | `NO_REPLY_HANDOVER_DELAY` (12 h) |

### 3.5 Recovery

`Maintenance.run` runs every sweep once at worker start-up and then every 10 minutes, so nothing depends on a restart to recover:
1. Jobs left `running` by a dead process are picked up by the claim query once their lock expires (§3.1).
2. **Unsent messages** (`stale_send_sweep`): outbound messages still `queued` after 60 s get a `send_message` job (dedupe `send:<message_id>`). This covers a crash between a commit and a send (D1). After 3 dead `send_message` rounds for one message, the message is marked `failed` with `retries_exhausted` instead, logged as `job.send_given_up`, and the console is notified with `message.created`.
3. **Writes** (`WriteBack.recover`, 08 §3.4): every unsettled write on our own key (`pending` or `sent`) idle for 90 s with no active `write_retry` job gets one, due at its `next_retry_at` or now.

### 3.6 Heartbeat and the stale-worker alert

- Each process upserts `process_heartbeat` (`'<role>:<host>:<pid>'`) every 15 s. A failed beat is logged and the loop goes on.
- The web process (`WorkerMonitor`) checks every 30 s. If the newest worker heartbeat is older than 60 s, it raises `worker_stale` with `{age_s}`. If no worker has ever beaten, it waits 60 s from its own start before raising. It clears the alert when a fresh heartbeat appears. That keeps the alert within the 2-minute target (Arch §9.1).
- In the same check, if any `queued` job has been due for more than 5 min (`BACKLOG_AFTER_S`), it raises `jobs_backlog` with the count of such jobs per kind and `oldest_s`, and updates them on each check. It clears the alert when none is left. Priority order alone does not stop this; it shows ops that the worker is not keeping up while `/readyz` stays green.
- `/readyz` reports `worker_heartbeat_age_s` (10 §3.8).

### 3.7 Maintenance (worker, every 10 min)

Sweeps run in this order; one that fails is logged as `maintenance.failed` and does not stop the others:
1. Write recovery (§3.5 step 3).
2. Jobs: delete `done` jobs finished more than 7 days ago; clear the `jobs_dead` alert when no job has died in the last 24 h.
3. Unsent messages (§3.5 step 2).
4. Housekeeping: delete `ops_session` and `customer_session` rows past `expires_at`, `rate_window` rows older than 1 day, and `pincode_cache` rows older than 24 h.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Handler raises | Exception | Retry with exponential backoff up to `max_attempts`, then `dead` and alert `jobs_dead`. `last_error` holds the class name and code only. | Ops sees the alert. The conversation shows up through `needs_ops` where the handler set it. |
| No handler for a kind | `NoHandler` | As a handler error: retried, then `dead` with the alert | Ops sees the alert |
| Lease busy | `ConversationBusy`, turned into `Requeue(1)` | Re-queued 1 s later, not counted as an attempt | A reply up to a second later |
| Handler hangs | `wait_for` 75 s | Treated as an exception. The job's lock (90 s) outlives the timeout, so no second worker starts it while the first still runs. | — |
| Worker crashes mid-job | Lock expires | Claimed again (§3.1) if attempts are left, otherwise `dead` with the alert. Handlers are idempotent. | Possibly a repeated message (T19) |
| A message that never sends | 3 dead `send_message` rounds | Marked `failed` (`retries_exhausted`) | The desk sees the failed message |
| Duplicate enqueue | `dedupe_key` conflict on an active job | Ignored (`enqueue` returns None) | — |
| Database down | Claim fails | Slot tasks back off from 1 s, doubling, up to 30 s | Delays everything until it is back |
| A `NOTIFY` is missed | — | 1 s fallback poll | At most 1 s later |

## 5. Dependencies

- Internal: `app.db` (`JobRepo`, `MessageRepo`, `ConversationRepo`, `SessionRepo`, `RateRepo`, `PincodeCacheRepo`, `HeartbeatRepo`), `app.conversation.TurnService`, `app.writeback.WriteBack`, `app.outbound.gate`, `app.recorder`.
- Configuration: `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY`, `EVAL_NO_REPLY_DELAY` (README §6).

## 6. Test plan

**Unit** (`tests/unit/test_writeback.py`)
- `job_backoff` grows, has jitter and caps at 300 s; `error_label` holds no message.

**Integration** (`tests/integration/test_jobs.py`, PostgreSQL, a test clock)
- Ordering: priority first, then deadline (`sort_at`), then the backlog job.
- `SKIP LOCKED`: 8 concurrent claimers on 100 jobs; each job runs exactly once.
- A NOTIFY wakes the runner.
- Crash: a dead worker's job runs again, and after `max_attempts` crashes it is `dead`.
- Dedupe: while a job is active only; after it is `done`, a new one can be enqueued.
- Failures back off, and a requeue counts no attempt.
- A hung handler and a missing one are failures.
- Lanes: 8 slots give one follow-up slot and two that may take `write_retry`; a lane claims only its kinds; 20 slow write retries hold 2 slots and a first contact still runs.
- `jobs_backlog` is raised for a job due more than 5 min, with its kind count and `oldest_s`, and cleared once it runs.

**Integration elsewhere**
- Silence gets one reminder, then the desk (`test_conversation.py`, eval delays).
- A message that never sends is given up; `worker_stale` is raised and cleared (`test_ingestion.py`).
- Write recovery (`test_writeback.py`).
