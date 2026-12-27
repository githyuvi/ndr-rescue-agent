# LLD 02: TMS client, rate limiter and eval key store

Implements ARCHITECTURE.md §6.1 (rate limit, TMS behaviour), T28 and invariant I1, and requirement M2. The client is the only module that sends requests to the TMS.

## 1. Data structures

### 1.1 Keys (`app/tms/models.py`)

```python
@dataclass(frozen=True)
class KeyRef:
    kind: Literal["own", "eval"]
    label: str              # 'own:<tenant_ref>' or 'eval:<tenant_ref>' — used as limiter key and in logs
    tenant_ref: str
    secret: SecretStr       # never logged, never stored in plain text (Arch §4.5, §7)
    def __repr__(self) -> str: return f"KeyRef({self.label})"
```

### 1.2 TMS models (`app/tms/models.py`)

`extra="ignore"` everywhere, because the docs are thin and new fields must not break us. `hide_input_in_errors=True`, and every customer field (name, phone, line1, pincode, landmark, courier remark, timeline detail) is left out of `repr`.

```python
class TmsCustomer(BaseModel):  name: str; phone: str; preferred_language: str | None = None   # any text (SD-58)
class TmsAddress(BaseModel):   line1: str; city: str; pincode: str; landmark: str | None = None
class TmsItem(BaseModel):      sku: str; name: str; qty: int
class NdrItem(BaseModel):
    ndr_id: str; awb: str; brand: str; reason_code: str = ""; courier_remark: str | None = None
    attempt_no: int; attempted_at: datetime; payment_mode: str; cod_amount: Decimal | None = None
    customer: TmsCustomer; address: TmsAddress; items: list[TmsItem]
    status: Literal["open", "closed"] | None = None      # sent only for a lookup by awb (§3.6)
class NdrEnvelope(BaseModel):  data: list[Any]; page: int; per_page: int; total: int; next_page: int | None
# BadItem, FeedPage: 03 §1. read_item(raw) -> NdrItem | BadItem: §3.8
class NextAttempt(BaseModel):  date: date; slot: Slot
class ShipmentEvent(BaseModel): at: datetime; event: str; detail: str | None = None   # detail can hold an address
class ShipmentSnapshot(BaseModel):          # what a write response carries: no brand, amount or timeline
    awb: str; status: str; payment_mode: str; address: TmsAddress | None = None
    next_attempt: NextAttempt | None = None  # still set after an RTO: trust ``status``
    opted_out: bool
class Shipment(ShipmentSnapshot):           # GET /v1/shipments/{awb}
    brand: str; cod_amount: Decimal | None = None; timeline: list[ShipmentEvent]
class PincodeInfo(BaseModel):  pincode: str; valid: bool; serviceable: bool

@dataclass(frozen=True)
class WriteResponse:
    shipment: ShipmentSnapshot | None   # None when a 2xx body could not be read: still applied
    replayed: bool                      # header idempotent-replay: true
    http_status: int
```

Write-back reads the full timeline with `get_shipment` when it needs it (08 §3.5).

### 1.3 Write bodies and canonical JSON (`app/tms/models.py`)

Frozen, `extra="forbid"`.

```python
class ReattemptBody(BaseModel): date: date; slot: Slot; note: str   # note is a fixed text (08 §3.6)
class AddressBody(BaseModel):   line1: str; landmark: str; city: str; pincode: str
class PaymentModeBody(BaseModel): mode: Literal["prepaid"] = "prepaid"
class RtoBody(BaseModel):       reason: str                         # fixed text per cause
class OptOutBody(BaseModel):    pass

def canonical_json(body: BaseModel) -> bytes: ...
    """Strings NFC-normalised, trimmed, inner whitespace collapsed; keys sorted; compact separators;
    UTF-8 without escaping. The bytes sent as the write body and hashed for its idempotency key (08 §3.6)."""
```

`canonical_json` lives in the client's models, not in write-back, because the client sends these bytes and must not import `app.writeback`.

### 1.4 Limiter types (`app/tms/limiter.py`)

```python
@dataclass(frozen=True) class Admitted: window_start: datetime; used: int
@dataclass(frozen=True) class WaitUntil: at: datetime; reason: Literal["ceiling", "blocked"]
@dataclass(frozen=True) class DeadlineExceeded: would_wait_s: float
AdmitResult = Admitted | WaitUntil | DeadlineExceeded

CEILINGS: Mapping[Priority, int]   # Settings.rate_ceilings, from RATE_CEILING_P0..P3, defaults 27/20/12/8
JITTER_S = 0.25
```

| Class | Used for | Ceiling | Expected use at pilot scale |
|---|---|---|---|
| **P0** | Writes, and reads that block a customer reply (pincode check, in-turn reconciliation) | 27 | Under 1 a minute on average, in bursts |
| **P1** | First-contact work: tail poll, eval-start lookup | 20 | About 1 a minute |
| **P2** | First load, sweep, closed check, catch-up, closure lookups | 12 | About 3 a minute |
| **P3** | Background reconciliation reads, set-up calls | 8 | About 0 |

A ceiling is on the total used in the minute, by every class. The highest one stops below 30 to leave a margin for clock skew between us and the TMS, whose window is a fixed clock minute [Obs].

### 1.5 TMS calls and what they do [Obs]

| Call | Class | On success | Worth knowing |
|---|---|---|---|
| `GET /v1/ndr?status=&page=&per_page=50` | P1 tail poll, P2 the rest of ingestion | `{data[], page, per_page, total, next_page}` | No time filter or sort; 50 a page at most |
| `GET /v1/ndr?awb=` | P1 eval start, P2 closure lookup | One item with its own `status` | A `status` filter is ignored here (n=1) |
| `GET /v1/shipments/{awb}` | P0 in a turn, P3 in the background | Status, payment mode, address, next attempt, opted out, timeline | 6–14% returned 5xx; all recovered within 3 retries |
| `GET /v1/pincodes/{pin}` | P0 | `{pincode, valid, serviceable}` | A non-numeric value gives a 404, so the format is checked in code first |
| `POST …/reattempt` | P0 | `REATTEMPT_SCHEDULED`; the NDR leaves the open feed | 422 `BAD_DATE`, `BAD_SLOT`; 409 `OPTED_OUT`. A second one overwrites the slot. |
| `POST …/address` | P0 | Snapshot with line1 masked; the NDR **stays open** | 422 `BAD_PINCODE`, `NOT_SERVICEABLE` |
| `POST …/payment-mode` | P0 | `PREPAID_PENDING` with a payment link; the NDR **stays open** | — |
| `POST …/rto` | P0 | `RTO_CONFIRMED`; the NDR leaves the open feed | 409 `OPTED_OUT` after an opt-out, so an RTO goes first |
| `POST …/opt-out` | P0 | `opted_out: true` | A booked slot is not cancelled |
| `POST /v1/webhooks`, `POST /v1/sandbox/ndr` | P3 | — | Set-up and tests only. The sandbox ignores an `awb` we send. |

A repeated `Idempotency-Key` returns the stored response with the header `idempotent-replay: true` (20 of 20), even when the payload differs.

## 2. Method signatures

```python
class RateLimiter(Protocol):
    async def admit(self, key: KeyRef, cls: Priority, deadline: Deadline) -> Admitted | DeadlineExceeded: ...
        """Waits, in a loop, until a slot is free or the deadline would be passed.
        Never returns WaitUntil to the caller: that is internal to the loop (§3.2)."""
    async def block(self, key: KeyRef, retry_after_s: float) -> None: ...
        """Records a 429's Retry-After as the shared blocked_until (only ever moves it later)."""

class PgRateLimiter(RateLimiter):            # own key, state in rate_window and rate_key (01 §1.6)
    def __init__(self, db: Database, clock: Clock, ceilings: Mapping[Priority, int], *, rng=None) -> None: ...
class MemoryRateLimiter(RateLimiter):        # grader keys; one per distinct grader key (§3.7)
    def __init__(self, clock: Clock, ceilings: Mapping[Priority, int], *, rng=None) -> None: ...

def make_http_client(base_url: str) -> httpx.AsyncClient: ...
    """One per process: http2=False, trust_env=False (proxy and netrc settings are ignored)."""
def recorder_alerts(db: Database, recorder: Recorder) -> AlertSink: ...   # raises an alert in its own transaction

class TmsClient:
    def __init__(self, http: httpx.AsyncClient, key: KeyRef, limiter: RateLimiter, clock: Clock, *,
                 read_retries: int = 3, alerts: AlertSink | None = None,
                 rng: random.Random | None = None) -> None: ...

    # reads: retried inside the client (§3.3)
    async def list_ndr(self, status: Literal["open","closed"], page: int, *,
                       priority: Priority, deadline: Deadline) -> FeedPage: ...
    async def find_ndr(self, awb: str, *, ndr_id: str | None = None,
                       priority: Priority, deadline: Deadline) -> NdrItem | None: ...   # §3.8
    async def get_shipment(self, awb: str, *, priority: Priority, deadline: Deadline) -> Shipment: ...
    async def check_pincode(self, pincode: str, *, deadline: Deadline) -> PincodeInfo: ...
        """Raises ValueError unless pincode matches ^[1-9][0-9]{5}$ (07 §3.3); nothing is sent. Always P0."""

    # writes: exactly ONE attempt each; Write-back owns retries (08 §3.2)
    async def reattempt(self, awb: str, body: ReattemptBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def update_address(self, awb: str, body: AddressBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def switch_prepaid(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def rto(self, awb: str, body: RtoBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def opt_out(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...

    # set-up and tests only: P3, a 60 s deadline unless one is given
    async def register_webhook(self, url: str, *, deadline: Deadline | None = None) -> None: ...
    async def create_test_ndr(self, reason_code: ReasonCode, language: str, customer_name: str, *,
                              deadline: Deadline | None = None) -> NdrItem: ...

async def iter_pages(client, status, start_page, *, priority, deadline_per_page_s) -> AsyncIterator[FeedPage]: ...  # §3.6

class TmsClientFactory:
    def __init__(self, settings: Settings, http: httpx.AsyncClient, db: Database, clock: Clock,
                 eval_keys: EvalKeyStore | None = None, *, alerts: AlertSink | None = None) -> None: ...
    def own(self) -> TmsClient: ...                       # TMS_API_KEY, PgRateLimiter; ConfigError when unset
    def for_eval(self, conversation_id: str) -> TmsClient: ...   # raises EvalSessionExpired (§2.1)
        # eval_keys is None in the worker, which never holds grader keys

class EvalKeyStore:                                       # app/tms/eval_keys.py
    """Web process memory. EvalService also stores the key sealed (§3.7)."""
    def __init__(self, crypto: Crypto, clock: Clock, ceilings: Mapping[Priority, int], *, rng=None) -> None: ...
    def register(self, conversation_id: str, secret: SecretStr) -> KeyRef: ...
        """Keys with the same secret share one KeyRef and one MemoryRateLimiter bucket."""
    def get(self, conversation_id: str) -> KeyRef | None: ...   # refreshes last use
    def limiter_for(self, conversation_id: str) -> MemoryRateLimiter | None: ...
    def release(self, conversation_id: str) -> None: ...   # on CLOSED with no active write
    def sweep_idle(self, now: datetime, idle: timedelta = timedelta(days=7)) -> int: ...
```

### 2.1 Errors (`app/tms/errors.py`)

```python
class TmsError(Exception): code: ClassVar[str]   # none carries a key, request, response body or TMS message
class TmsUnavailable(TmsError):   ...  # TMS_UNAVAILABLE: 5xx or network failure after the read retries
class TmsTransient(TmsError):     ...  # TMS_TRANSIENT: one write attempt hit 5xx or any httpx.RequestError: outcome unknown
class TmsRateLimited(TmsError):   retry_after_s: float   # TMS_RATE_LIMITED: a 429 on a write
class TmsDeadline(TmsError):      ...  # TMS_DEADLINE: the limiter or a backoff would pass the deadline; for a write, nothing was sent
class TmsNoSlot(TmsDeadline):     ...  # TMS_NO_SLOT: the limiter had no slot before the deadline; nothing was sent
class TmsRejected(TmsError):      http_status: int; tms_code: str   # TMS_REJECTED: 409 or 422, a definite "not applied"
class TmsAuthError(TmsError):     ...  # TMS_AUTH: 401 or 403, or a key with characters that cannot be sent
class TmsNotFound(TmsError):      ...  # TMS_NOT_FOUND: 404, or an AWB that fails the path check (§3.3)
class TmsClientError(TmsError):   http_status: int; tms_code: str | None   # TMS_CLIENT_ERROR: any other non-success status
class TmsProtocolError(TmsError): ...  # TMS_PROTOCOL: a 2xx body that fails its model
class EvalSessionExpired(AppError): code = "EVAL_SESSION_EXPIRED"; http_status = 409
```

## 3. Algorithms

### 3.1 Admit, PostgreSQL limiter (own key)

All times come from the database clock (`now()`), so the web and worker processes agree on the window even if their own clocks drift [LLD].

`RateRepo.try_admit` runs in a transaction of its own, committed at once, because the window row stays locked until then. The inserts that make sure this minute's rows exist are separate statements from the `UPDATE`: a data-modifying CTE in the same statement would not be visible to it [LLD].

```sql
-- 1. ensure the rows exist
INSERT INTO rate_key(key_label) VALUES ($1) ON CONFLICT DO NOTHING;
INSERT INTO rate_window(key_label, window_start) VALUES ($1, date_trunc('minute', now()))
  ON CONFLICT DO NOTHING;

-- 2. claim a slot atomically
UPDATE rate_window w
   SET used = used + 1, used_by_class[$2 + 1] = used_by_class[$2 + 1] + 1
 WHERE w.key_label = $1 AND w.window_start = date_trunc('minute', now())
   AND w.used < $3                                       -- this class's ceiling
   AND NOT EXISTS (SELECT 1 FROM rate_key k
                    WHERE k.key_label = $1 AND k.blocked_until > now())
RETURNING used;

-- 3. read the window, the block and the database clock (for the wait)
SELECT now() AS now, w.window_start, w.used, k.blocked_until FROM rate_window w JOIN rate_key k USING (key_label)
 WHERE w.key_label = $1 AND w.window_start = date_trunc('minute', now());
```

A row returned by step 2 means **Admitted**. Otherwise the wait is computed from step 3:
- the key is blocked (`blocked_until > now`) and the window still has room, or the block runs past the minute boundary: `WaitUntil(blocked_until, "blocked")`. A short `Retry-After` is therefore not stretched to the end of the minute;
- otherwise: `WaitUntil(next minute boundary, "ceiling")`.

`block()` runs `INSERT INTO rate_key (key_label, blocked_until) VALUES ($1, now() + make_interval(secs => $2)) ON CONFLICT (key_label) DO UPDATE SET blocked_until = greatest(rate_key.blocked_until, excluded.blocked_until)`.

### 3.2 Admit loop (both limiters)

```text
loop:
  r = try_admit(key, cls)
  if r is Admitted: return r
  wait = max(0, r.at - now) + jitter(0..250 ms)  # now from the clock that owns the window; jitter spreads processes
  if not deadline.fits(wait): return DeadlineExceeded(wait)
  await clock.sleep(wait)
```

Ceilings are on the **total** used in the minute (§1.4). With `used = 20`, P1 waits while P0 is still admitted up to 27. P0 therefore always keeps at least 7 slots.

`MemoryRateLimiter` runs the same algorithm on `{window_start: used}` and `blocked_until` behind an `asyncio.Lock`, using `clock.now()`.

### 3.3 Request with retries (reads)

Before anything is sent, two input checks run, because an AWB can come from an eval request:
- an AWB must match `^[A-Za-z0-9_\-]{1,64}$`, or `TmsNotFound` is raised; it is also URL-quoted into the path;
- the key must be printable ASCII (`[\x21-\x7e]+`), or `TmsAuthError` is raised without quoting it.

Every request (read or write) first checks that the deadline has not expired, then admits through the limiter, then sends with `Timeout(connect, read, write, pool)` = `(3, 10, 3, 3)` seconds, each capped by the deadline. It logs `tms.request` with method, path template, status, latency, attempt, priority and tenant ref.

```text
def _read(method, path, cls, deadline, parse):
  attempt = 0
  loop:
    admit(key, cls, deadline) or raise TmsNoSlot           # 5xx and retries count against the window [Arch]
    try: resp = await http.request(method, path, headers=auth, timeout=timeout)
    except httpx.RequestError: resp = None                # any network error; the exception is not kept
    if resp and resp.is_success: return parse(resp.json())       # TmsProtocolError on schema failure
    if resp and resp.status == 429:
        ra = parse_retry_after(resp); await limiter.block(key, ra); continue   # the limiter waits; not an attempt
    if resp and resp.status < 500: raise classify(resp)  # §3.4 table; 401/403 on our own key alerts
    attempt += 1
    if attempt > read_retries: raise TmsUnavailable
    b = backoff(attempt)                                  # §3.5
    if not deadline.fits(b): raise TmsDeadline
    await clock.sleep(b)
```

Repeated 429 waits are bounded by the deadline. Every background caller passes a finite deadline: no call waits forever.

### 3.4 Single write attempt

```text
def _write(path, body, idempotency_key, deadline):
  if not idempotency_key: raise ValueError                  # the TMS would not dedupe
  admit(key, P0, deadline) or raise TmsNoSlot
  try resp = POST path, content=canonical_json(body), headers={Authorization, Content-Type, Idempotency-Key}
  except httpx.RequestError:  raise TmsTransient             # the TMS may have applied it
  5xx  -> raise TmsTransient
  429  -> await limiter.block(key, ra); raise TmsRateLimited(ra)
  2xx  -> WriteResponse(shipment=ShipmentSnapshot or None if unreadable,
                        replayed = header('idempotent-replay').lower() == 'true')
  else -> raise classify(resp)
```

`classify(resp)`, shared by reads and writes:

| Status | Error |
|---|---|
| 409, 422 | `TmsRejected(status, error.code or "UNKNOWN")`: `BAD_DATE`, `BAD_SLOT`, `BAD_PINCODE`, `NOT_SERVICEABLE`, `OPTED_OUT` |
| 401, 403 | `TmsAuthError`. On our own key it also logs `tms.auth_failed` and raises alert `tms_auth_failed`. |
| 404 | `TmsNotFound` |
| any other | `TmsClientError(status, error.code)` |

Only `error.code` is read from an error body, and only if it matches `^[A-Z0-9_]{1,40}$`. The TMS message is never read: it may hold customer data.

A 2xx whose body does not fit `ShipmentSnapshot` still counts as applied: the write returns `shipment=None`. The schema-mismatch alert is still raised (§4).

The body sent is the same canonical JSON whose hash went into the idempotency key (08 §3.1).

### 3.5 Backoff and Retry-After

- `backoff(n) = uniform(0, min(8, 0.5 × 2^(n−1)))` seconds: full jitter, base 0.5 s, factor 2, cap 8 s.
- `parse_retry_after`: whole seconds, or an HTTP date. If it is missing or unreadable, wait until the next minute boundary plus 1 s [LLD]. The value is clamped to the range 1–120 s.

### 3.6 Pagination helper

`list_ndr` asks for `per_page=50`. `find_ndr` sends only `awb=` and returns one NDR (§3.8) with its own `status`; the TMS ignores a status filter there.

```python
async def iter_pages(client, status, start_page, *, priority, deadline_per_page_s) -> AsyncIterator[FeedPage]:
    page = start_page
    while page is not None:
        p = await client.list_ndr(status, page, priority=priority,
                                  deadline=Deadline.after(clock, deadline_per_page_s))
        yield p
        page = p.next_page
```

The caller decides how far to go (03 §3.3). The helper only follows `next_page`.

### 3.7 Eval key lifecycle

1. `POST /api/eval/conversations`: `register(conversation_id, secret)`. The `KeyRef` is shared by secret: the store is keyed internally by `lookup_hash(secret)`, never by the secret. The `KeyRef` is dropped once no conversation holds it; its `MemoryRateLimiter` (which holds no secret) stays until the next sweep, so a quick re-register keeps the minute's count.
2. Each eval turn: `for_eval(conversation_id)`. A missing entry raises `EvalSessionExpired`, except where 05 §3.9 allows a turn without TMS access.
3. When the conversation is `CLOSED` and has no `pending` or `sent` write: `release`.
4. Every hour (the first run 24 h after start) the web process runs `sweep_idle`, which drops entries idle for 7 days and limiters no key uses, and deletes expired `eval_key` rows (10 §3.9).
5. The key is also sealed into `eval_key` at the start call. An eval message with no key in memory reads it back and registers it (DEV-032).

### 3.8 Reading the feed record by record

- `list_ndr` returns a `FeedPage` (03 §1). The envelope stays strict: a body without `data`, `total` or `next_page` is a `TmsProtocolError`. Each record is then parsed on its own, and one that fails becomes a `BadItem` with the path of the bad field, never a value.
- `NdrItem.reason_code` is `str`: any text, and `""` when it is missing or not text. `preferred_language` is `str | None`; a value that is not text is `None`.
- `ndr_id` must be a `Code` (01 §1.9) and `awb` one path segment, because they go into the timeline, logs and paths. Text that PostgreSQL cannot store (NUL, half a surrogate pair) makes a record a `BadItem` with the field `text`.
- `find_ndr(awb, ndr_id=None)`: with an `ndr_id`, exactly that NDR; without one (eval start), the open NDR of the AWB if there is one, else the first. The path of a single record stays strict: an unusable one is a `TmsProtocolError`.
- `TmsNoSlot(TmsDeadline)`: the limiter had no slot before the deadline, or the key is blocked by a 429. Nothing was sent. Callers that catch `TmsDeadline` need no change; the poller does not count it as a failure.
- Classes: P1 for the tail poll, P2 for sweep, first load, closed check, catch-up and lookups.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| 5xx on a read | Status ≥ 500 | Up to 3 retries with backoff (6–14% of reads failed, all recovered within 3 retries [Obs]). Then `TmsUnavailable`. | Caller-specific: poll tick retried next tick (03), eval start 502 (10), pincode reply asks to resend (05) |
| 5xx, timeout or dropped connection on a write | Status, or a network exception after the request was sent | `TmsTransient`. Write-back retries **with the same key** (08). | None, if a retry or the reconciliation settles it |
| 429 | Status 429 | Shared `blocked_until` for every process (own key) or the bucket (grader key). Reads wait in the limiter and continue, up to the deadline. Writes record the block and raise `TmsRateLimited`; write-back decides when to retry (08 §3.2). | Up to 33 s of waiting [Obs] |
| Deadline would pass while waiting for a slot | Admit loop | `TmsNoSlot` | Eval: the honest "confirming" reply (05 §3.11) |
| 409 or 422 | Status | `TmsRejected(code)` | Customer is asked again (08, 05) |
| 401 or 403 on our own key | Status | `TmsAuthError`. Alert `tms_auth_failed` [LLD]. | Polling and writes stop until the key is fixed |
| 401 or 403 on a grader key | Status | `TmsAuthError`, mapped to 401 `TMS_KEY_REJECTED` by the eval API (10 §3.9). No alert. | Grader sees the error |
| A 2xx body that doesn't fit the model | Pydantic error, or not JSON | Logged as `tms.schema_mismatch` with the path template and the field name only. Alert `tms_schema_mismatch` [LLD]. A read raises `TmsProtocolError`, which the caller treats as a failed call (the pincode check returns `CheckUnavailable`, 07 §3.3). A write returns `shipment=None` and counts as applied. | Read: as a failed call. Write: none |
| Raising an alert fails | Exception in the alert sink | Logged as `tms.alert_failed`. The call's own result or error is returned unchanged. | None |
| AWB or key with characters that cannot be sent | Pattern checks (§3.3) | `TmsNotFound` (AWB) or `TmsAuthError` (key). Nothing is sent. | Eval: 404 or 401 |
| Secret appears in an exception or repr | — | `SecretStr`, `KeyRef.__repr__`, and the logger's redaction filter (README §4) | — |
| Grader key not in memory and no unexpired stored key | `EvalKeyStore.get` and `EvalKeyRepo.use` return None | `EvalSessionExpired` (409) | Grader must call the start endpoint again |

## 5. Dependencies

- `httpx` (`AsyncClient(base_url=TMS_BASE_URL, http2=False, trust_env=False)`), `pydantic`.
- Internal: `app.core` (clock, deadline, crypto, ids), `app.config` (`Settings`), `app.db` (`RateRepo` for `PgRateLimiter`), `app.recorder` (alerts, through `recorder_alerts`).
- Configuration: `TMS_BASE_URL`, `TMS_API_KEY`, `RATE_CEILING_P0`…`RATE_CEILING_P3` (README §6).

## 6. Test plan

**Unit** (`tests/unit/test_tms_client.py`, `test_tms_keys.py`: fake transport via `httpx.MockTransport`, frozen clock)
- Reads: 5xx then 200 returns the item with 2 admits recorded; four 5xx raise `TmsUnavailable`; network failures are retried; 429 with `Retry-After: 7` calls `block(7)` and does not count as an attempt; a missing `Retry-After` waits to the next minute plus 1 s; the `Retry-After` forms.
- Writes: one attempt only; the `Idempotency-Key` header is present; the body bytes equal the canonical JSON; each of the five writes uses its path and body; `idempotent-replay: true` sets `replayed`; an unreadable 2xx counts as applied; a timeout raises `TmsTransient`, not `TmsUnavailable`; 429 blocks and raises; 409 `OPTED_OUT` and 422 `BAD_DATE` raise `TmsRejected` with the code; other statuses; a write without an idempotency key is refused.
- Backoff: values stay within `[0, min(8, 0.5·2^(n−1))]`; it never sleeps past the deadline; no slot or an expired deadline sends nothing; timeouts are capped by the deadline.
- A malformed pincode and a bad AWB are never sent; a key with unsendable characters is refused without being quoted.
- Schema mismatch alerts without the data; a failing alert does not hide the error; only our own key raises the auth alert.
- `KeyRef` and every `TmsError` render without the secret (`repr`, `str`, a log record).
- `find_ndr` and pagination stop at `next_page = null`.
- `EvalKeyStore`: one `KeyRef` and bucket per secret, release, idle sweep.

**Integration** (`tests/integration/test_tms.py`, PostgreSQL and the fault-injecting fake TMS in `tests/integration/fake_tms.py`)
- `PgRateLimiter`: 40 concurrent P2 admits within one minute admit exactly 12, and P0 admits continue to 27; a new limiter object keeps the count, because the state is in the database; a `Retry-After` recorded by one instance makes another wait.
- Every call works over HTTP; a lost response then a replay; a 429 from the TMS is waited out; grader keys have their own bucket; auth and schema failures raise alerts; the pincode check uses the real cache.
- The fake applies the rate limit per key with a fixed clock minute, returns random 5xx at a configured rate (5xx count against the window), and in "lost response" mode applies the write and then drops the connection. It replays the stored response for a repeated key. 500 mixed calls at a 15% fault rate: our own count of requests per minute never exceeds 30 (Arch §9.1).
- The fault soak (`test_fault_soak.py`, 05 §6) runs the same fake end to end.
