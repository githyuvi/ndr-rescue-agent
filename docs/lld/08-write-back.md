# LLD 08: Write-back

Implements HLD §2.6 (write lifecycle), §3.4 (F4: ledger rules L1–L5, execution, reconciliation), §4.10 (idempotency key), invariant I5 (only Write-back creates outbox rows or calls TMS write methods), T5–T8, and requirements M2 and M4 (no double booking, full timeline). Decisions applied: SD-10, SD-11, SD-13, SD-19, SD-20, SD-24, SD-41, SD-46. Code: `app/writeback/` (`executor.py`, `ledger.py`, `keys.py`, `reconcile.py`, `reads.py`), `app/core/writes.py` and `app/db/repos/write.py`.

## 1. Data structures

The result types live in `app/core/writes.py`, so that the pure decision code can read them without importing write-back.

```python
RefusalReason = Literal["ALREADY_BOOKED","AFTER_RTO","DUPLICATE","NOT_ALLOWED","REATTEMPT_PENDING"]

@dataclass(frozen=True)
class WriteHandle:
    write_id: str; action: Action; idempotency_key: str; status: WriteStatus; reused: bool   # reused: L5

@dataclass(frozen=True)
class Refused: reason: RefusalReason

WriteResult = Confirmed(replayed: bool = False) | Reconciled() | Rejected(code: str)
            | Pending(next_retry_at: datetime | None) | Failed()          # Pending None: no background retry (eval)

# app/writeback/executor.py
RETRY_SCHEDULE = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=60))
    # offsets from the first attempt (HLD §3.4)
READ_BEFORE_RETRY_AFTER = timedelta(minutes=30)      # T8: the TMS may have forgotten the key (H6)
INLINE_MAX_ATTEMPTS = 4                              # attempts inside one execute() call [LLD]
BACKGROUND_DEADLINE_S = 60
RECOVERY_IDLE_S = 90                                 # longer than any inline execution and the conversation lease
SETTLE_GRACE = timedelta(seconds=90)                 # write_settled delay after an inline write
EARLY_TOLERANCE = timedelta(seconds=30)              # clock difference between a job's due time and this process
AFTER_RTO_CODE = "AFTER_RTO"

# app/writeback/reconcile.py
CLOCK_SLACK = timedelta(minutes=2)                   # for "an event after our first attempt" (§3.5)
```

The table is `write_action` (01 §1.5). `payload_enc` holds the canonical JSON sealed, because an address payload is PII.

## 2. Method signatures

```python
class WriteBack:
    def __init__(self, db, tms: TmsClientFactory, queue: JobQueue, recorder, crypto, clock, *, rng=None) -> None: ...
    async def request(self, tx: Tx, conv: ConversationRow, action: Action,
                      payload: WriteBody | Mapping[str, Any] | None = None, *,
                      source: Literal["agent","human"], user_id: int | None = None) -> WriteHandle | Refused: ...
        """Runs inside the caller's transaction: the one that moves the conversation to WRITING
        (or STOPPING), so the outbox row and the state commit together (HLD §5.1 'write durability').
        The payload may be a plain mapping, so that code without TMS imports can describe a write."""
    async def execute(self, write_id: str, *, deadline: Deadline, priority: Priority = Priority.P0,
                      background: bool = False) -> WriteResult: ...
        """Attempts with the same key, classifies, reconciles. Never raises a TMS error to the caller.
        Writes are always sent at P0; ``priority`` is for the inline reads."""
    async def resume(self, write_id: str) -> None: ...        # the write_retry job (§3.3)
    async def recover(self, idle_s: float = 90) -> int: ...   # maintenance (§3.4, 04 §3.5)

# app/writeback/ledger.py (pure)
def after_rto(rows: Sequence[WriteRow], shipment_status: str | None) -> bool: ...
def evaluate(rows, *, ndr_id, action, payload_hash, shipment_status) -> Refused | WriteRow | None: ...
    # Refused, the row to reuse, or None: add a new row

# app/writeback/keys.py
WriteBody = ReattemptBody | AddressBody | PaymentModeBody | RtoBody | OptOutBody     # 02 §1.3
BODY_MODELS: dict[Action, type[WriteBody]]
def canonicalise(action: Action, body: WriteBody | Mapping[str, Any] | None = None) -> WriteBody: ...
def payload_hash(body: WriteBody) -> str: ...
def idempotency_key(conversation_id: str, action: Action, body: WriteBody) -> str: ...
# canonical_json is in app/tms/models.py (02 §1.3)

# app/writeback/reconcile.py
def visible(w: WriteRow, body: WriteBody, s: Shipment) -> bool: ...
class Reconciler:
    async def check(self, w: WriteRow, *, tms: TmsClient, priority: Priority, deadline: Deadline) -> bool | None: ...
        """True: the change is visible in shipment state. False: it is not. None: the read failed."""

# app/writeback/reads.py: read access for other modules, which may not import repos/write.py (I5)
async def get_write(tx, write_id) -> WriteRow: ...
async def list_writes(tx, conversation_id) -> list[WriteRow]: ...
def write_body(w: WriteRow, crypto: Crypto) -> WriteBody: ...       # holds an address: never log it
```

## 3. Algorithms

### 3.1 Request: the ledger (HLD §3.4)

```text
request(tx, conv, action, payload, source, user_id):
  body = canonicalise(action, payload)               # §3.6
  h = payload_hash(body); key = idempotency_key(conv.id, action, body)
  ndr = NdrRepo.get; shipment_status = SELECT … FROM shipment … FOR UPDATE       # the shipment lock
  new row: key_ref = 'eval' if conv.channel == 'eval' else 'own'; payload sealed
  twice at most (the second pass follows a lost insert race):
    rows = every write of the shipment, FOR UPDATE
    verdict = ledger.evaluate(rows, ndr_id, action, h, shipment_status)
    Refused → timeline WRITE_REFUSED {action, code: reason}; return it
    an existing row → return WriteHandle(row, reused = True)                     # L5
    None → insert (ON CONFLICT DO NOTHING on write_action_ledger_l1)
           inserted: timeline WRITE_REQUESTED {write_id, action, source, payload_hash}; return WriteHandle
  return Refused("DUPLICATE") (after timeline WRITE_REFUSED)

ledger.evaluate(rows, ndr_id, action, h, shipment_status, source):
  # L3: after RTO, only opt-out (SD-19, SD-20)
  if action != OPT_OUT and (shipment_status == 'RTO_CONFIRMED'
                            or any row action = RTO with status in (confirmed, reconciled)):
      return Refused("AFTER_RTO")
  # L6: no desk RTO while a re-attempt of the shipment is pending or sent; a booked one allows it (SD-53)
  if action == RTO and source == 'human' and any row action = REATTEMPT with status in (pending, sent):
      return Refused("REATTEMPT_PENDING")
  same = rows for this NDR and action with status in (pending, sent, confirmed, reconciled)
  # L2: a booked re-attempt is final (SD-13, SD-24)
  if action == REATTEMPT and some row of same is confirmed or reconciled:
      return that row if its payload_hash == h else Refused("ALREADY_BOOKED")
  if not same: return None
  # L5: the same payload repeats the active write and adds nothing; L1: one active or successful write
  return same[0] if same[0].payload_hash == h else Refused("DUPLICATE")
```

- L4 (opt-out only after RTO is final) is enforced by the STOP plan's order (05 §3.6), not by `request`.
- `NOT_ALLOWED` is part of the type but no ledger rule returns it; the brand check of desk actions raises `VALIDATION_FAILED` instead (05 §3.10).
- `rejected` and `failed` rows don't count for L1 or L5. A corrected payload therefore gets a new row and a new key (T6). The *same* payload after a `failed` write gets a new row with the **same** key, which is exactly what the TMS's replay is for. That is why `idempotency_key` isn't unique in the table (01 §1.5).
- The shipment row lock serialises two concurrent requests (an agent and a desk user, say) for the same shipment, even when it has no write rows yet. The partial unique index is the backstop. Lock order everywhere: shipment, then conversation, then contact.

### 3.2 Execute

```text
execute(write_id, deadline, priority, background):
  w = load; if w.status is final: return its stored result
  tms = own client, or for_eval(conversation) if w.key_ref == 'eval'   # EvalSessionExpired → schedule_next
  reads = P3 if background else priority
  # The ledger is checked again before sending, for L3 only (SD-19): a queued write must not undo an RTO.
  if action not in (RTO, OPT_OUT) and after_rto(shipment rows, last_status):
      seen = reconcile check if the write was ever attempted (it may have been applied before the RTO), else False
      None → schedule_next(w); True → settle RECONCILED; False → settle REJECTED(AFTER_RTO)
  # T8: any attempt more than 30 min after the first reads first, inline or background
  if w.first_attempt_at and now - w.first_attempt_at > READ_BEFORE_RETRY_AFTER:
      seen = reconciler.check(w, tms, reads, deadline)
      None → schedule_next(w)                  # can't read, so don't risk a blind retry
      True → settle RECONCILED
  for attempt in 1..INLINE_MAX_ATTEMPTS:
      mark sent: status sent, attempts + 1, last_attempt_at = now, first_attempt_at = coalesce(…, now)
         (nothing to mark: it was settled meanwhile → return the stored result)
      timeline WRITE_ATTEMPT {attempt}
      try:  r = tms.<endpoint>(w.awb, body, idempotency_key = w.idempotency_key, deadline)
      except TmsRejected as e:       return settle(REJECTED, code = e.tms_code)
      except (TmsAuthError, TmsNotFound, TmsClientError) as e:
                                     return settle(REJECTED, code = e.code, alert tms_write_client_error)
      except TmsRateLimited as e:    if deadline.fits(e.retry_after_s + 1): continue       # the limiter waits
                                     else break
      except (TmsTransient, TmsDeadline):
                                     b = backoff(attempt)                                   # 02 §3.5
                                     if attempt < INLINE_MAX_ATTEMPTS and deadline.fits(b + 1): sleep b; continue
                                     else break
      else: return settle(CONFIRMED, replayed = r.replayed, shipment_status = r.shipment.status if any)
  # outcome still unknown: reconcile by reading the shipment (HLD §3.4 stage 4)
  if deadline.fits(2) and reconciler.check(w, tms, reads, deadline) is True: return settle(RECONCILED)
  return schedule_next(w)

schedule_next(w):
  eval key:                              next_retry_at = null, round unchanged      # no background retry [Arch §4.5]
  next_retry_at more than 30 s ahead:    keep it and the round                      # an extra attempt uses no round
  otherwise: next = next_retry(first_attempt_at or now, retry_round, now)           # max(first + schedule[round], now)
             schedule used up → settle FAILED with alert writes_failed
             else retry_round + 1
  status pending, next_retry_at; if set: enqueue write_retry (due next, dedupe write_retry:<id>:<round>, 2 attempts)
  return Pending(next_retry_at)
```

The endpoint per action: `reattempt` → `reattempt`, `address` → `update_address`, `payment_mode` → `switch_prepaid`, `rto` → `rto`, `opt_out` → `opt_out` (02 §2).

### 3.3 Settle and background retries

**`settle(w, status, …)`** runs in one transaction:
- Lock the shipment (the same lock order as `request`). Set the final status, `settled_at`, `reject_code`, `replayed`, and clear `next_retry_at`. If the row was already final, return its stored result and do nothing else.
- Timeline `WRITE_CONFIRMED` (or `WRITE_REPLAYED` when replayed), `WRITE_RECONCILED`, `WRITE_REJECTED` or `WRITE_FAILED`, with `{write_id, action, code?}`.
- `shipment.last_status` from the response snapshot, when there is one. The reconciler also stores the status it reads.
- An applied (confirmed or reconciled) `reattempt` or `rto` marks the NDR closed (03 §3.8). An applied `reattempt`, `address` or `payment_mode` sets `handled_by_us = true` (SD-10); closing the conversation sets it too (SD-55).
- The alert named by the caller (`tms_write_client_error`, `writes_failed`), and `tms_validation_mismatch` for a `BAD_DATE` or `BAD_SLOT` rejection, because our own checks had accepted the date.
- `NOTIFY write.updated` with the status.
- For a write on our own key: enqueue `write_settled` (dedupe `write_settled:<write_id>`), due now for a background write, or 90 s later for an inline one. An inline caller applies its own result well within that, and the job (which finds the conversation no longer `WRITING`) does nothing; if the caller died, the job applies the result (05 §3.10).

**`resume(write_id)`** is the `write_retry` handler:
1. Guard: the write is not final, and it is on our own key. If its `next_retry_at` is more than 30 s ahead, a later round is scheduled: do nothing.
2. `execute(background = True, deadline = 60 s, priority = P0)`. Writes stay P0 even in the background, because a customer has been told "we're confirming".

Retry timing, for a write first attempted at T: T + 1, + 5, + 15 min, each a normal retry with the same key; T + 60 min, read first (T8), then retry only if the change is not visible. After that round the write is `failed`, and the conversation goes to the ops queue (05 §3.9).

### 3.4 Lost responses and recovery: why this is safe

| Fault | What happens |
|---|---|
| Request applied, response lost (timeout or 5xx) | The retry uses the same key. The TMS replays the stored response with `idempotent-replay: true` [Obs 20/20]. The write is `confirmed`, with timeline `WRITE_REPLAYED`. |
| Every inline retry fails | A shipment read reconciles it (§3.5). |
| Our process crashes after the commit, before or after the TMS call | **Recovery** (`recover`, every 10 min from maintenance, DEV-007): every write on our own key that is `pending` or `sent`, has no active `write_retry` job, and either has `next_retry_at` set or has been idle for 90 s, gets a `write_retry` job due at `next_retry_at` or now. It retries with the same key. Eval writes are left alone: the worker holds no grader key. |
| The TMS forgot the key (retention unknown, A4 and H6) | After 30 min we read before retrying (T8), so a forgotten key can't cause a second booking. |
| Two rows for one outcome (a bug, or an agent and a desk user at once) | The shipment lock and the ledger refuse the second (L1 or L5). If two keys were ever made, the payload-derived key still collapses them into one TMS effect (T7). |
| A write queued before an RTO | Checked again before sending (§3.2): reconciled if it was applied before the RTO, else `rejected(AFTER_RTO)` (SD-19). |

### 3.5 Reconciliation evidence (HLD §3.4 table) [Obs]

```text
check(w, tms, priority, deadline):
  try s = tms.get_shipment(w.awb, priority, deadline) except TmsError: return None
  store shipment.last_status = s.status
  since = (w.first_attempt_at or w.created_at) - CLOCK_SLACK
  match w.action:
    REATTEMPT:    s.status == 'REATTEMPT_SCHEDULED' and s.next_attempt == (body.date, body.slot)
    ADDRESS:      exists e in s.timeline with e.event == 'ADDRESS_UPDATED' and e.at >= since
                  and s.address.pincode == body.pincode        # line1 is masked in TMS responses
    PAYMENT_MODE: s.payment_mode == 'PREPAID_PENDING'
                  or exists e with e.event == 'PAYMENT_LINK_SENT' and e.at >= since
    RTO:          s.status == 'RTO_CONFIRMED'
    OPT_OUT:      s.opted_out is True
```

### 3.6 Canonical payload and key (HLD §4.10)

```text
canonicalise(action, body):
  body may be a model of the action's type (any other model is refused) or a mapping
  reattempt.note = REATTEMPT_NOTE (07 §1.1)        # any other text would change the key
  address.pincode = its digits only
  validate with the action's model; an rto.reason must be one of RTO_REASON
  return the model re-read from canonical_json(body)      # strings NFC, trimmed, inner whitespace collapsed
canonical_json(body) = json.dumps(tidied fields, sort_keys=True, separators=(",", ":"),
                                  ensure_ascii=False).encode()          # 02 §1.3; dates as 'YYYY-MM-DD'
payload_hash(body)   = sha256(canonical_json(body)).hexdigest()[:16]
idempotency_key      = f"ndr1:{conversation_id}:{action}:{payload_hash}"     # about 60 characters (H6)
```

The bytes sent as the request body are exactly `canonical_json(body)` (02 §3.4). A retry hashes and sends the same bytes.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Ledger refuses | §3.1 | `Refused(reason)` and timeline `WRITE_REFUSED`. The agent maps it (05 §4). The desk API returns 409 `LEDGER_REFUSED` with the reason (10 §2). | Customer told the booking stands, or the desk sees the reason |
| A write queued before an RTO is about to be sent | §3.2 L3 re-check | `reconciled` if visible, else `rejected(AFTER_RTO)` | The conversation closes or is handed over (05 §3.9) |
| 409 or 422 | `TmsRejected` | `rejected(code)`. The conversation asks again (05 §3.9). A `BAD_DATE` or `BAD_SLOT` also raises `tms_validation_mismatch`. | Asked again |
| 409 `OPTED_OUT` | `TmsRejected` | `rejected(OPTED_OUT)`. The conversation closes as opted out with `needs_ops(tms_opted_out)` (05 §3.9). In a STOP plan an earlier write rejected this way sets `needs_ops(stop_write_failed)` (05 §3.6). | No reply |
| Other 4xx | Client errors | `rejected` plus alert `tms_write_client_error` | Handed to ops |
| 5xx, timeout, 429 past the deadline | Transient | Retry inline, reconcile, then `pending` with a background retry (live) or the ops queue (eval) | "We're confirming your booking" |
| Grader key lost | `EvalSessionExpired` | `schedule_next`: `Pending(None)`, so the write goes to the ops queue | Handed to ops |
| Shipment read fails during the T8 check | `check` returns None | No blind retry. The next round is scheduled, and the last round makes it `failed`. | Possibly the ops queue |
| Database error while settling | asyncpg error | The exception propagates. The job retries, or recovery picks the row up after 90 s idle. The TMS call is repeated safely with the same key. | — |
| Retry rounds used up | `retry_round` at the end of the schedule | `failed`, alert `writes_failed`, conversation `handover(write_unresolved)` | The ops queue |

## 5. Dependencies

- Internal: `app.tms` (client, factory and body models), `app.db.repos` (`WriteRepo` (I5), `ShipmentRepo`, `NdrRepo`), `app.jobs.queue`, `app.recorder`, `app.domain.dates` (`REATTEMPT_NOTE`, `RTO_REASON`), `app.core` (crypto, writes).

## 6. Test plan

**Unit** (`tests/unit/test_writeback.py`)
- Keys: key order, whitespace and the Unicode form do not change the hash; the bytes and the hash are stable; the note is always the fixed text; the same input gives the same key and a new slot a new key; bodies that do not fit their action are refused.
- Ledger (in-memory rows): no rows means a new row; L1 one active write per NDR and action, and L5 repeats it; L2 a booked re-attempt is final; an unsettled re-attempt refuses another as a duplicate; L3 after an RTO only opt-out; rejected and failed rows do not count.
- The retry schedule counts from the first attempt.

**Integration** (`tests/integration/test_writeback.py`: fault-injecting fake TMS, PostgreSQL)
- A confirmed write updates everything (status, timeline, shipment, NDR, notification, `write_settled`); every action confirms or reconciles.
- A lost response settles as a replay with one effect; four lost responses settle by reading the shipment; a wrong slot stays pending with a retry at T + 1 min.
- The retry schedule runs out and the write fails; an extra attempt before the retry is due uses no round.
- A forgotten key does not double-book (T8); an old write that cannot be read is not retried blind.
- A 429 waits and succeeds.
- A crash before the attempt, and a crash after `sent`, recover with the same key; a crash leaves eval writes alone.
- A rejected address then a corrected one (a new row and a new key); a bad date raises the mismatch alert; another client error is rejected with an alert.
- An agent and a desk user at once make one row; booked then another slot is refused and recorded.
- Nothing but opt-out after an RTO, even for a pending write.
- An eval write uses the grader's key and has no background retry.
- Faults at random never double-book. The fault soak (05 §6) covers 1,000 outcomes end to end.
