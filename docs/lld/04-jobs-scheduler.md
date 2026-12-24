# LLD 04: Jobs, timers, heartbeat and maintenance

Implements HLD §3.5 (F5 timers), §2.3 (job runner placement, heartbeat) and T4 (guard on fire, no cancellation). The queue lives in PostgreSQL (`job`, 01 §1.6) [Arch].

## 1. Data structures

### 1.1 Job kinds

| Kind | Created by | Priority | Due | Handler calls | Guard on fire | Max attempts |
|---|---|---|---|---|---|---|
| `process_inbound` | Inbound router, for a web chat message (09 §3.5) | 0 | now | `TurnService.handle_inbound` | Message not processed yet | 8 |
| `send_message` | Gate, after a retryable send error (09 §3.3) | 0 | backoff | `OutboundGate.send(message_id)` | Message still `queued` | 6 |
| `write_settled` | Write-back, when a background retry settles (08 §3.4) | 1 | now | `TurnService.on_write_settled` | Conversation still `WRITING` or `STOPPING` | 8 |
| `stop_plan` | STOP turn (05 §3.6) | 1 | now, then +30 s while waiting | `TurnService.advance_stop_plan` | `state = STOPPING` | 30 |
| `write_retry` | Write-back (08 §3.3) | 1 | first attempt + 1, 5, 15, 60 min | `WriteBack.resume(write_id)` | Write still `pending` and `next_retry_at` not null | 2 per round |
| `first_contact` | Ingestion (03 §3.6) | 2 new, 4 backlog | now, `sort_at` = deadline | `TurnService.start` | `state = NEW`, agent mode | 6 |
| `ndr_closed` | Ingestion (03 §3.8) | 3 | now | `TurnService.on_ndr_closed` | Conversation not `CLOSED` | 8 |
| `reminder` | `TurnService.start` (D2) | 3 | opener send + `NO_REPLY_REMINDER_DELAY` (12 h), or `EVAL_NO_REPLY_DELAY` (5 m) for eval [SD-12, T17] | `TurnService.on_timer(REMINDER)` | §3.3 | 6 |
| `handover` | Reminder sent | 3 | reminder + `NO_REPLY_HANDOVER_DELAY`, or the eval delay | `TurnService.on_timer(HANDOVER)` | §3.3 | 6 |

Lower numbers run first. Inside one priority, jobs run in `sort_at` order. For `first_contact` that is "new NDRs first, then by deadline" [Arch §4.1].

### 1.2 Python types

```python
class JobKind(StrEnum): PROCESS_INBOUND; SEND_MESSAGE; WRITE_SETTLED; STOP_PLAN; WRITE_RETRY
                        FIRST_CONTACT; NDR_CLOSED; REMINDER; HANDOVER

@dataclass(frozen=True)
class NewJob:
    kind: JobKind; priority: int; due_at: datetime; sort_at: datetime | None = None
    conversation_id: str | None = None; write_id: str | None = None; message_id: str | None = None
    dedupe_key: str | None = None; max_attempts: int = 8

class Requeue(Exception):
    """Raised by a handler to run again later without counting an attempt (for example, lease busy)."""
    def __init__(self, delay_s: float) -> None: ...

class Handler(Protocol):
    async def __call__(self, job: JobRow) -> None: ...   # returns normally = done
```

## 2. Method signatures

```python
class JobQueue:
    async def enqueue(self, tx: Tx, job: NewJob) -> int | None: ...
        """INSERT … ON CONFLICT (dedupe_key) WHERE active DO NOTHING; then pg_notify('job_ready', kind).
        Returns None when an active job with the same dedupe_key exists."""
    async def claim(self, worker_id: str, lock_s: int = 90) -> JobRow | None: ...
    async def complete(self, job_id: int) -> None: ...
    async def fail(self, job_id: int, error: BaseException) -> None: ...   # retry with backoff or mark dead
    async def requeue(self, job_id: int, delay_s: float) -> None: ...      # attempts unchanged

class JobRunner:
    def __init__(self, queue: JobQueue, handlers: Mapping[JobKind, Handler], *, concurrency: int = 8,
                 clock: Clock) -> None: ...
    async def run(self, stop: asyncio.Event) -> None: ...

class Heartbeat:
    async def run(self, role: Literal["web", "worker"], stop: asyncio.Event) -> None: ...   # every 15 s

class Maintenance:
    async def run(self, stop: asyncio.Event) -> None: ...     # worker, every 10 min
```

## 3. Algorithms

### 3.1 Claim

```sql
UPDATE job SET status = 'running', locked_by = $1, locked_until = now() + make_interval(secs => $2)
 WHERE id = (
   SELECT id FROM job
    WHERE (status = 'queued' AND due_at <= now())
       OR (status = 'running' AND locked_until < now())     -- a worker died mid-job
    ORDER BY priority, sort_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING *;
```

A job taken back from a dead worker keeps its `attempts`. The runner adds 1 when the new run starts, so a job that crashes the process every time still reaches `max_attempts` and stops.

### 3.2 Runner loop

```text
run(stop):
  listen on 'job_ready' with a dedicated connection
  start `concurrency` slot tasks:
    loop until stop:
      job = queue.claim(worker_id)
      if job is None: wait for a NOTIFY or 1 s, whichever comes first   # fallback poll [Prop]
      else:
        attempts += 1
        try: await asyncio.wait_for(handler(job), timeout=75)          # below the 90 s lock
             queue.complete(job.id)
        except Requeue as r: queue.requeue(job.id, r.delay_s)
        except Exception as e:
             queue.fail(job.id, e)       # due_at = now + min(300, 2^attempts) s with jitter;
                                         # dead at max_attempts, then alert jobs_dead with {kind, job_id}
```

Each handler is idempotent and checks its guard first. A job that runs twice (after a crash, or after a lock expires while the handler is still running) therefore does no harm. Writes are covered by idempotency keys and the ledger. Messages are at least once (T19).

### 3.3 Reminder and handover guards (HLD §3.5)

```text
reminder guard (all must hold, read fresh under the lease):
  state in (OPENED,) and mode = agent
  opener message delivery in (sent, delivered, read)          # D2: armed at send
  no inbound message since the opener
  reminder_sent_at is null
  contact not opted out
→ action: post the reminder to the chat (09), state REMINDED,
          set reminder_sent_at, enqueue handover

handover guard:
  state = REMINDED and mode = agent
  no inbound message since the reminder
→ action: HANDED_OVER(no_reply), needs_ops, no TMS write [Req], no customer message (D3)
```

When the customer replies, nothing is cancelled. The guards simply fail when the jobs fire (T4).

### 3.4 Delay chosen per conversation (T17)

```python
def no_reply_delays(conv: ConversationRow, s: Settings) -> tuple[timedelta, timedelta]:
    if conv.channel == "eval":
        return s.eval_no_reply_delay, s.eval_no_reply_delay        # 5 min each [SD-12]
    return s.no_reply_reminder_delay, s.no_reply_handover_delay      # 12 h each [SD-12]
```

### 3.5 Recovery on start-up

When the worker starts:
1. Jobs left `running` by a dead process are picked up by the claim query once their lock expires.
2. Outbound messages stuck in `queued` for more than 60 s with no active `send_message` job get one (dedupe key `send:<message_id>`). This covers a crash between a commit and a send (D1).
3. `pending` writes with `next_retry_at` set and no active `write_retry` job get one.

Steps 2 and 3 also run every 10 minutes from `Maintenance`, so nothing depends on a restart to recover.

### 3.6 Heartbeat and the stale-worker alert

- Each process upserts `process_heartbeat` every 15 s.
- The web process checks every 30 s. If the newest worker heartbeat is older than 60 s, it raises `worker_stale`. It clears the alert when a fresh heartbeat appears. That keeps the alert within the 2-minute target (HLD §5.1).
- `/readyz` reports `worker_heartbeat_age_s` (10 §3.8).

### 3.7 Maintenance (worker, every 10 min)

- Delete `done` jobs finished more than 7 days ago, and `rate_window` rows older than 1 day (HLD §5.3).
- Delete `ops_session` rows past `expires_at`, and `pincode_cache` rows older than 24 h.
- Run the recovery steps from §3.5.
- Clear the `jobs_dead` alert when no job has died in the last 24 h.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Handler raises | Exception | Retry with exponential backoff up to `max_attempts`, then `dead` and alert `jobs_dead`. `last_error` holds the class name and code only. | Ops sees the alert. The conversation shows up through `needs_ops` where the handler set it. |
| Lease busy | Handler raises `Requeue(1)` | Re-queued 1 s later, not counted as an attempt | A reply up to a second later |
| Handler hangs | `wait_for` 75 s | Treated as an exception. The job's lock (90 s) outlives the timeout, so no second worker starts it while the first still runs. | — |
| Worker crashes mid-job | Lock expires | Claimed again (§3.1). Handlers are idempotent. | Possibly a repeated message (T19) |
| Duplicate enqueue | `dedupe_key` conflict | Ignored | — |
| Database down | Claim fails | Slot tasks back off from 1 s to 30 s | Delays everything until it is back |
| A `NOTIFY` is missed | — | 1 s fallback poll | At most 1 s later |

## 5. Dependencies

- Internal: `app.db` (`JobRepo`), `app.conversation.TurnService`, `app.writeback.WriteBack`, `app.outbound.gate`, `app.recorder`.
- Configuration: `NO_REPLY_REMINDER_DELAY`, `NO_REPLY_HANDOVER_DELAY`, `EVAL_NO_REPLY_DELAY` (HLD §4.13).

## 6. Test plan

**Unit**
- `no_reply_delays` for an eval and a web chat conversation.
- Backoff of `fail()`: grows, has jitter, caps at 300 s; marks `dead` at `max_attempts`.

**Integration** (PostgreSQL, frozen clock)
- Ordering: with jobs at priority 2 (deadlines in 10 min and 5 min) and priority 4 (deadline passed), the claim order is 5 min, 10 min, then the backlog job.
- `SKIP LOCKED`: 8 concurrent claimers on 100 jobs; each job runs exactly once.
- Crash: claim a job, never complete it; after the lock expires another worker runs it; after `max_attempts` crashes it is `dead`.
- Dedupe: enqueueing `first_contact:<id>` twice creates one job; after it is `done`, a new one can be enqueued.
- Reminder guard: opener sent, no reply, 12 h pass, so one reminder goes out and a handover job exists. A reply at 11 h means the reminder job does nothing. Two reminder jobs (forced) give one reminder (the gate also checks, 09 §3.3).
- Eval conversation: the reminder fires after 5 minutes and the handover 5 minutes later, with no message sent at the handover.
- Recovery: a `queued` outbound message older than 60 s with no job gets a `send_message` job after a restart.
- Heartbeat: stop the worker; within 90 s `GET /api/alerts` lists `worker_stale`.
