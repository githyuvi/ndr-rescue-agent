# LLD 08: Write-back

Implements HLD §2.6 (write lifecycle), §3.4 (F4: ledger rules L1–L5, execution, reconciliation), §4.10 (idempotency key), invariant I5 (only Write-back creates outbox rows or calls TMS write methods), T5–T8, and requirements M2 and M4 (no double booking, full timeline). Decisions applied: SD-08, SD-10, SD-11, SD-13, SD-19, SD-20, SD-21, SD-24.

## 1. Data structures

```python
@dataclass(frozen=True)
class WriteHandle:
    write_id: str; action: Action; idempotency_key: str; status: WriteStatus; reused: bool   # reused: L5

@dataclass(frozen=True)
class Refused:
    reason: Literal["ALREADY_BOOKED","AFTER_RTO","DUPLICATE","NOT_ALLOWED"]

class WriteResult:   # tagged union returned by execute()
    Confirmed(replayed: bool); Reconciled(); Rejected(code: str); Pending(next_retry_at: datetime | None); Failed()

RETRY_SCHEDULE = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=60))
    # offsets from the first attempt [Prop, HLD §3.4]
READ_BEFORE_RETRY_AFTER = timedelta(minutes=30)      # T8, until H6 says how long keys are kept
INLINE_MAX_ATTEMPTS = 4                              # attempts inside one execute() call [LLD]
CLOCK_SLACK = timedelta(minutes=2)                   # for "event after our first attempt" (§3.5)

ACTION_ENDPOINT = {REATTEMPT: "reattempt", ADDRESS: "update_address", PAYMENT_MODE: "switch_prepaid",
                   RTO: "rto", OPT_OUT: "opt_out"}
```

The table is `write_action` (01 §1.5). `payload_enc` holds the canonical JSON sealed, because an address payload is PII.

## 2. Method signatures

```python
class WriteBack:
    async def request(self, tx: Tx, conv: ConversationRow, action: Action, payload: WriteBody, *,
                      source: Literal["agent","human"], user_id: int | None = None) -> WriteHandle | Refused: ...
        """Runs inside the caller's transaction: the one that moves the conversation to WRITING
        (or STOPPING), so the outbox row and the state commit together (HLD §5.1 'write durability')."""
    async def execute(self, write_id: str, *, deadline: Deadline, priority: Priority = Priority.P0,
                      background: bool = False) -> WriteResult: ...
        """Attempts with the same key, classifies, reconciles. Never raises a TMS error to the caller."""
    async def resume(self, write_id: str) -> None: ...
        """write_retry job handler (04): T8 read first if needed, execute(background=True),
        then enqueue write_settled when the result is final."""

def canonical_json(body: WriteBody) -> bytes: ...
def payload_hash(body: WriteBody) -> str: ...
def idempotency_key(conversation_id: str, action: Action, body: WriteBody) -> str: ...

class Reconciler:
    async def check(self, w: WriteRow, *, tms: TmsClient, priority: Priority, deadline: Deadline) -> bool | None: ...
        """True: the change is visible in shipment state. False: it is not. None: the read failed."""
```

## 3. Algorithms

### 3.1 Request: the ledger (HLD §3.4)

```text
request(tx, conv, action, body, source):
  body = canonicalise(body)                       # §3.6
  h = payload_hash(body); key = idempotency_key(conv.id, action, body)
  rows = SELECT … FROM write_action WHERE tenant_ref = conv.tenant_ref AND awb = ndr.awb FOR UPDATE
  # L3: after RTO, only opt-out (SD-19, SD-20)
  if action != OPT_OUT and (shipment.last_status == 'RTO_CONFIRMED'
                            or any row action = RTO with status in (confirmed, reconciled)):
      return Refused("AFTER_RTO")
  same = rows for this NDR and action with status in (pending, sent, confirmed, reconciled)
  # L2: a booked re-attempt is final (SD-13, SD-24)
  if action == REATTEMPT and any(s.status in (confirmed, reconciled) for s in same):
      return WriteHandle(...) if same[0].payload_hash == h else Refused("ALREADY_BOOKED")
  # L5: the same payload repeats the active write and adds nothing
  if same and same[0].payload_hash == h: return WriteHandle(same[0], reused = True)
  # L1: one active or successful write per (NDR, action)
  if same: return Refused("DUPLICATE")
  insert write_action (status pending, key_ref = 'eval' if conv.channel == 'eval' else 'own', …)
      on unique violation of write_action_ledger_l1: re-read and apply L5, or return Refused("DUPLICATE")
  timeline WRITE_REQUESTED {action, write_id, source, payload_hash}
  return WriteHandle(...)
```

- L4 (opt-out only after RTO is final) is enforced by the STOP plan's order (05 §3.6), not by `request`.
- `rejected` and `failed` rows don't count for L1 or L5. A corrected payload therefore gets a new row and a new key (T6). The *same* payload after a `failed` write gets a new row with the **same** key, which is exactly what the TMS's replay is for. That is why `idempotency_key` isn't unique in the table (01 §1.5).
- `FOR UPDATE` on the shipment's rows serialises two concurrent requests (an agent and a desk user, say) for the same shipment. The partial unique index is the backstop.

### 3.2 Execute

```text
execute(write_id, deadline, priority, background):
  w = load; if w.status is final: return its result
  tms = own client, or for_eval(conversation) if w.key_ref == 'eval'   # EvalSessionExpired → Pending(None)
  if background and w.first_attempt_at and now - w.first_attempt_at > READ_BEFORE_RETRY_AFTER:   # T8
      seen = reconciler.check(w, tms, P3, deadline)
      if seen is True: settle(w, RECONCILED); return Reconciled
      if seen is None: return schedule_next(w)            # can't read, so don't risk a blind retry
  for attempt in 1..INLINE_MAX_ATTEMPTS:
      mark sent: status = sent, attempts + 1, last_attempt_at = now, first_attempt_at = coalesce(…, now)
      timeline WRITE_ATTEMPT {attempt, write_id}
      try:  r = tms.<endpoint>(w.awb, body, idempotency_key = w.idempotency_key, deadline = deadline)
      except TmsRejected as e:       settle(w, REJECTED, code = e.tms_code); return Rejected(e.tms_code)
      except (TmsAuthError, TmsNotFound, TmsClientError) as e:
                                     settle(w, REJECTED, code = e.code); alert tms_write_client_error
                                     return Rejected(e.code)
      except TmsRateLimited as e:    if deadline.fits(e.retry_after_s + 1): continue       # limiter waits
                                     else break
      except (TmsTransient, TmsDeadline):
                                     b = backoff(attempt)                                   # 02 §3.5
                                     if attempt < INLINE_MAX_ATTEMPTS and deadline.fits(b + 1): sleep b; continue
                                     else break
      else:
          settle(w, CONFIRMED, replayed = r.replayed, snapshot = r.shipment)
          return Confirmed(r.replayed)
  # outcome still unknown: reconcile by reading the shipment (HLD §3.4 stage 4)
  if deadline.fits(2):
      seen = reconciler.check(w, tms, priority = P0 if not background else P3, deadline = deadline)
      if seen is True: settle(w, RECONCILED); return Reconciled
  return schedule_next(w)

schedule_next(w):
  status = pending
  if w.key_ref == 'eval': next_retry_at = null; return Pending(None)       # no background retry [Arch §4.5]
  if w.retry_round >= len(RETRY_SCHEDULE): settle(w, FAILED); return Failed
  next = w.first_attempt_at + RETRY_SCHEDULE[w.retry_round]; retry_round + 1; next_retry_at = max(next, now)
  enqueue write_retry(write_id, due = next, dedupe write_retry:<id>:<round>)
  return Pending(next)
```

**`settle(w, status, …)`** runs in one transaction:
- Status, `settled_at`, `reject_code`, `replayed`.
- Timeline `WRITE_CONFIRMED`, `WRITE_REPLAYED`, `WRITE_REJECTED`, `WRITE_RECONCILED` or `WRITE_FAILED`, with `{write_id, action, code?}`.
- `shipment.last_status` from the snapshot, when there is one.
- For a confirmed or reconciled `reattempt` or `rto`: `ndr_event.tms_status = closed` (03 §3.8). For any confirmed or reconciled fix: `handled_by_us = true` (SD-10).
- `NOTIFY write.updated`.

### 3.3 Background retries

`resume(write_id)` is the `write_retry` handler:
1. Guard: the write is still `pending` and `next_retry_at` is not null.
2. `execute(background = True, deadline = 60 s, priority = P0)`. Writes stay P0 even in the background, because a customer has been told "we're confirming".
3. When the result is final (confirmed, reconciled, rejected or failed), enqueue `write_settled` for the conversation (04). `TurnService.on_write_settled` then applies `decide_after_write` under the lease (05 §3.9).

Retry timing, for a write first attempted at T: T + 1, + 5, + 15 min, each a normal retry with the same key; T + 60 min, read first (T8), then retry only if the change is not visible. After that round the write is `failed`, and the conversation goes to the ops queue.

### 3.4 Lost responses: why this is safe

| Fault | What happens |
|---|---|
| Request applied, response lost (timeout or 5xx) | The retry uses the same key. The TMS replays the stored response with `idempotent-replay: true` [Obs 20/20]. The write is `confirmed`, with timeline `WRITE_REPLAYED`. |
| Every inline retry fails | A shipment read reconciles it (§3.5). |
| Our process crashes after the TMS applied the write | The outbox row is `sent`. A `write_retry` job, or the maintenance sweep (04 §3.5), retries with the same key. |
| The TMS forgot the key (retention unknown, A4 and H6) | After 30 min we read before retrying (T8), so a forgotten key can't cause a second booking. |
| Two rows for one outcome (a bug, or an agent and a desk user at once) | The ledger refuses the second (L1 or L5). If two keys were ever made, the payload-derived key still collapses them into one TMS effect (T7). |

### 3.5 Reconciliation evidence (HLD §3.4 table) [Obs]

```text
check(w, tms, priority, deadline):
  try s = tms.get_shipment(w.awb, priority, deadline) except TmsError: return None
  since = w.first_attempt_at - CLOCK_SLACK
  match w.action:
    REATTEMPT:    s.status == 'REATTEMPT_SCHEDULED' and s.next_attempt == (body.date, body.slot)
    ADDRESS:      exists e in s.timeline with e.event == 'ADDRESS_UPDATED' and e.at >= since
                  and s.address.pincode == body.pincode        # line1 is masked in TMS responses
    PAYMENT_MODE: s.payment_mode == 'PREPAID_PENDING'
                  or exists e with e.event == 'PAYMENT_LINK_SENT' and e.at >= since
    RTO:          s.status == 'RTO_CONFIRMED'
    OPT_OUT:      s.opted_out is True
  also: shipment.last_status = s.status
```

### 3.6 Canonical payload and key (HLD §4.10)

```text
canonicalise(body):
  every string NFC-normalised and trimmed, inner whitespace collapsed
  reattempt.note = REATTEMPT_NOTE (07 §1.1); rto.reason = RTO_REASON[cause]   # fixed texts, no timestamps
  date as 'YYYY-MM-DD' (IST); slot lower-case; pincode digits only
canonical_json(body) = json.dumps(body.model_dump(mode="json"), sort_keys=True,
                                  separators=(",", ":"), ensure_ascii=False).encode()
payload_hash(body)   = sha256(canonical_json(body)).hexdigest()[:16]
idempotency_key      = f"ndr1:{conversation_id}:{action}:{payload_hash}"     # about 60 characters (H6)
```

The bytes sent as the request body are exactly `canonical_json(body)` (02 §3.4). A retry hashes and sends the same bytes.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Ledger refuses | §3.1 | `Refused(reason)`. The agent maps it (05 §4). The desk API returns 409 `LEDGER_REFUSED` with the reason (10 §2). | Customer told the booking stands, or the desk sees the reason |
| 409 or 422 | `TmsRejected` | `rejected(code)`. The conversation asks again (05 §3.9). A `BAD_DATE` or `BAD_SLOT` also raises `tms_validation_mismatch`. | Asked again |
| 409 `OPTED_OUT` on an RTO in a STOP plan | `TmsRejected` | `rejected`, ops flag (05 §3.6, HLD §3.6.5) | — |
| Other 4xx | Client errors | `rejected` plus alert `tms_write_client_error` | Handed to ops |
| 5xx, timeout, 429 past the deadline | Transient | Retry inline, reconcile, then `pending` with a background retry (live) or the ops queue (eval) | "We're confirming your booking" |
| Grader key lost | `EvalSessionExpired` | `Pending(None)`, so the write goes to the ops queue | Handed to ops |
| Shipment read fails during the T8 check | `check` returns None | No blind retry. The next round is scheduled, and the last round makes it `failed`. | Possibly the ops queue |
| Database error while settling | asyncpg error | The exception propagates. The job retries. The TMS call is repeated safely with the same key. | — |
| Retry rounds used up | `retry_round` at the end of the schedule | `failed`, alert `writes_failed`, conversation `handover(write_unresolved)` | The ops queue |

## 5. Dependencies

- Internal: `app.tms` (client and factory), `app.db.repos.WriteRepo` (I5), `app.jobs.queue`, `app.recorder`, `app.domain.dates` (constants), `app.core.crypto`.

## 6. Test plan

**Unit**
- `canonical_json`: key order and whitespace don't change the hash; NFC and NFD forms of a Devanagari line1 hash the same; the reattempt note is always the fixed text.
- `idempotency_key`: same input gives the same key; a changed slot gives a new key; the length stays under 80 characters.
- Ledger (in-memory rows): every L1–L5 case; a `rejected` row then a new payload is accepted; a `failed` row then the same payload gives a new row with the same key; opt-out after RTO is accepted (SD-20); a re-attempt after a confirmed RTO is refused (SD-19); a second, different re-attempt after a booking is refused for both `agent` and `human` (SD-24).

**Integration** (fault-injecting fake TMS, PostgreSQL)
- Lost response on attempt 1 → replay on attempt 2 → `confirmed, replayed`; the fake records exactly one applied effect.
- Lost responses on all 4 inline attempts → reconciliation read finds `REATTEMPT_SCHEDULED` with the right slot → `reconciled`; with the wrong slot → `pending` and a `write_retry` job at T + 1 min.
- The fake "forgets" keys after 20 min; the T + 60 retry reads first, sees the change, and does not post again. Without T8 the test shows a double booking, so the test guards the rule.
- 422 `NOT_SERVICEABLE` → `rejected`, and a corrected pincode then creates a new row and a new key.
- Concurrency: an agent and a desk user request a re-attempt for the same NDR at once; one row exists afterwards.
- Eval key: pending at the deadline → `next_retry_at` is null and no job exists.
- Crash after `mark sent` and before the response: on restart the maintenance sweep retries once with the same key; one TMS effect.
- **Soak** (CI nightly): 1,000 confirmed outcomes at a 15% 5xx rate and a 5% lost-response rate. Assert zero double effects in the fake TMS, every write final or `pending` with a job, and a complete timeline for each (`WRITE_REQUESTED` … final event).
