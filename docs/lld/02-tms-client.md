# LLD 02: TMS client, rate limiter and eval key store

Implements HLD §4.7 (TMS API as consumed), §4.11 (rate-limiter contract) and invariant I1, and requirement M2. The client is the only module that sends requests to the TMS.

## 1. Data structures

### 1.1 Keys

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

`extra="ignore"` everywhere, because the docs are thin and new fields must not break us.

```python
class TmsCustomer(BaseModel):  name: str; phone: str; preferred_language: Literal["en","hi","ta"] | None
class TmsAddress(BaseModel):   line1: str; city: str; pincode: str; landmark: str | None = None
class TmsItem(BaseModel):      sku: str; name: str; qty: int
class NdrItem(BaseModel):
    ndr_id: str; awb: str; brand: str; reason_code: ReasonCode; courier_remark: str | None
    attempt_no: int; attempted_at: datetime; payment_mode: str; cod_amount: Decimal | None
    customer: TmsCustomer; address: TmsAddress; items: list[TmsItem]
    status: Literal["open", "closed"] | None = None      # the item's own status (HLD §4.1 [Obs n=1])
class NdrPage(BaseModel):      data: list[NdrItem]; page: int; per_page: int; total: int; next_page: int | None
class NextAttempt(BaseModel):  date: date; slot: Slot
class ShipmentEvent(BaseModel): at: datetime; event: str; detail: str | None = None
class Shipment(BaseModel):
    awb: str; brand: str; status: str; payment_mode: str; cod_amount: Decimal | None
    address: TmsAddress | None; next_attempt: NextAttempt | None; opted_out: bool
    timeline: list[ShipmentEvent]
class PincodeInfo(BaseModel):  pincode: str; valid: bool; serviceable: bool

@dataclass(frozen=True)
class WriteResponse:
    shipment: Shipment | None       # write responses carry a snapshot (address line1 masked)
    replayed: bool                  # header idempotent-replay: true
    http_status: int
```

### 1.3 Write bodies

```python
class ReattemptBody(BaseModel, frozen=True): date: date; slot: Slot; note: str   # note from a fixed template (HLD §4.10)
class AddressBody(BaseModel, frozen=True):   line1: str; landmark: str; city: str; pincode: str
class PaymentModeBody(BaseModel, frozen=True): mode: Literal["prepaid"] = "prepaid"
class RtoBody(BaseModel, frozen=True):       reason: str                         # fixed text per cause
class OptOutBody(BaseModel, frozen=True):    pass
```

### 1.4 Limiter types

```python
@dataclass(frozen=True) class Admitted: window_start: datetime; used: int
@dataclass(frozen=True) class WaitUntil: at: datetime; reason: Literal["ceiling", "blocked"]
@dataclass(frozen=True) class DeadlineExceeded: would_wait_s: float
AdmitResult = Admitted | WaitUntil | DeadlineExceeded

CEILINGS: Mapping[Priority, int]   # from RATE_CEILING_P0..P3, defaults 27/20/12/8 (HLD §4.11)
```

## 2. Method signatures

```python
class RateLimiter(Protocol):
    async def admit(self, key: KeyRef, cls: Priority, deadline: Deadline) -> Admitted | DeadlineExceeded: ...
        """Waits, in a loop, until a slot is free or the deadline would be passed.
        Never returns WaitUntil to the caller: that is internal to the loop (§3.2)."""
    async def block(self, key: KeyRef, retry_after_s: float) -> None: ...
        """Records a 429's Retry-After as the shared blocked_until (only ever moves it later)."""

class PgRateLimiter(RateLimiter): ...        # own key, state in rate_window and rate_key (01 §1.6)
class MemoryRateLimiter(RateLimiter): ...    # grader keys; one per EvalKeyStore entry

class TmsClient:
    def __init__(self, http: httpx.AsyncClient, key: KeyRef, limiter: RateLimiter,
                 clock: Clock, *, read_retries: int = 3) -> None: ...

    # reads: retried inside the client (§3.3)
    async def list_ndr(self, status: Literal["open","closed"], page: int, *,
                       priority: Priority, deadline: Deadline) -> NdrPage: ...
    async def find_ndr(self, awb: str, *, priority: Priority, deadline: Deadline) -> NdrItem | None: ...
    async def get_shipment(self, awb: str, *, priority: Priority, deadline: Deadline) -> Shipment: ...
    async def check_pincode(self, pincode: str, *, deadline: Deadline) -> PincodeInfo: ...
        """Precondition: pincode matches ^[1-9][0-9]{5}$ (07 §3.3). Always P0."""

    # writes: exactly ONE attempt each; Write-back owns retries (08 §3.2)
    async def reattempt(self, awb: str, body: ReattemptBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def update_address(self, awb: str, body: AddressBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def switch_prepaid(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def rto(self, awb: str, body: RtoBody, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...
    async def opt_out(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse: ...

    # set-up and tests only
    async def register_webhook(self, url: str) -> None: ...
    async def create_test_ndr(self, reason_code: ReasonCode, language: str, customer_name: str) -> NdrItem: ...

class TmsClientFactory:
    def own(self) -> TmsClient: ...                       # TMS_API_KEY, PgRateLimiter
    def for_eval(self, conversation_id: str) -> TmsClient: ...   # raises EvalSessionExpired (§2.1)

class EvalKeyStore:
    """Web process memory. EvalService also stores the key sealed (§3.7)."""
    def register(self, conversation_id: str, secret: SecretStr) -> KeyRef: ...
        """Keys with the same secret share one KeyRef and one MemoryRateLimiter bucket."""
    def get(self, conversation_id: str) -> KeyRef | None: ...
    def release(self, conversation_id: str) -> None: ...   # on CLOSED with no active write
    def sweep_idle(self, now: datetime, idle: timedelta = timedelta(days=7)) -> int: ...
```

### 2.1 Errors (`app/tms/errors.py`)

```python
class TmsError(Exception): code: str
class TmsUnavailable(TmsError):   ...  # 5xx or network failure after read retries (code TMS_UNAVAILABLE)
class TmsTransient(TmsError):     ...  # one write attempt hit 5xx, a timeout or a connection error: outcome unknown
class TmsRateLimited(TmsError):   retry_after_s: float   # a 429 that the deadline cannot absorb
class TmsDeadline(TmsError):      ...  # the limiter or a backoff would pass the deadline
class TmsRejected(TmsError):      http_status: int; tms_code: str   # 409 or 422: a definite "not applied"
class TmsAuthError(TmsError):     ...  # 401 or 403
class TmsNotFound(TmsError):      ...  # 404
class TmsClientError(TmsError):   http_status: int; tms_code: str | None   # any other 4xx
class TmsProtocolError(TmsError): ...  # a 2xx body that fails its model
class EvalSessionExpired(AppError): code = "EVAL_SESSION_EXPIRED"; http_status = 409
```

## 3. Algorithms

### 3.1 Admit, PostgreSQL limiter (own key)

All times come from the database clock (`now()`), so the web and worker processes agree on the window even if their own clocks drift [LLD].

Two statements, each in autocommit. The first makes sure this minute's row exists. A data-modifying CTE in the same statement as the `UPDATE` would not be visible to it, so they are kept separate [LLD].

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
RETURNING used, window_start;
```

A row returned means **Admitted**. If no row comes back, one read of `rate_key.blocked_until` gives `WaitUntil(max(blocked_until, next minute boundary))`. `block()` runs `UPDATE rate_key SET blocked_until = greatest(coalesce(blocked_until, now()), now() + $2 * interval '1 second') WHERE key_label = $1`.

### 3.2 Admit loop (both limiters)

```text
loop:
  r = try_admit(key, cls)
  if r is Admitted: return r
  wait = r.at - now + jitter(0..250 ms)          # jitter spreads processes over the boundary
  if not deadline.fits(wait): return DeadlineExceeded(wait)
  await clock.sleep(wait)
```

Ceilings are on the **total** used in the minute (HLD §4.11). With `used = 20`, P1 waits while P0 is still admitted up to 27. P0 therefore always keeps at least 7 slots.

`MemoryRateLimiter` runs the same algorithm on `{window_start: used}` and `blocked_until` behind an `asyncio.Lock`, using `clock.now()`.

### 3.3 Request with retries (reads)

```text
def _read(method, path, cls, deadline, parse):
  attempt = 0
  loop:
    admit(key, cls, deadline) or raise TmsDeadline         # 5xx and retries count against the window [Arch]
    timeout = Timeout(connect=3, read=deadline.cap(10), write=3, pool=3)   # HLD §4.7
    try: resp = await http.request(method, path, headers=auth, timeout=timeout)
    except (ConnectError, ConnectTimeout, ReadTimeout, RemoteProtocolError): resp = None
    if resp and resp.is_success: return parse(resp.json())       # TmsProtocolError on schema failure
    if resp and resp.status == 429:
        ra = parse_retry_after(resp); await limiter.block(key, ra); continue   # not counted as an attempt
    if resp is None or resp.status >= 500:
        attempt += 1
        if attempt > read_retries: raise TmsUnavailable
        b = backoff(attempt)                              # §3.5
        if not deadline.fits(b): raise TmsDeadline
        await clock.sleep(b); continue
    raise classify_4xx(resp)                              # §3.4
```

Repeated 429 waits are bounded by the deadline. Every background caller passes a finite deadline: no call waits forever.

### 3.4 Single write attempt

```text
def _write(path, body, key, deadline):
  admit(key, P0, deadline) or raise TmsDeadline
  try resp = POST path, json=canonical(body), headers={Authorization, Idempotency-Key: key}
  except network error or timeout:  raise TmsTransient       # the TMS may have applied it
  2xx  -> WriteResponse(shipment=parse_or_none(resp), replayed = header('idempotent-replay') == 'true')
  429  -> await limiter.block(key, ra); raise TmsRateLimited(ra)
  5xx  -> raise TmsTransient
  409, 422 -> raise TmsRejected(status, body.error.code)     # BAD_DATE, BAD_SLOT, BAD_PINCODE, NOT_SERVICEABLE, OPTED_OUT
  401, 403 -> raise TmsAuthError
  404  -> raise TmsNotFound
  else -> raise TmsClientError
```

The body sent is the same canonical JSON whose hash went into the idempotency key (08 §3.1).

### 3.5 Backoff and Retry-After

- `backoff(n) = uniform(0, min(8, 0.5 × 2^(n−1)))` seconds: full jitter, base 0.5 s, factor 2, cap 8 s [Prop, HLD §3.4].
- `parse_retry_after`: integer seconds, or an HTTP date. If it is missing or unreadable, wait until the next minute boundary plus 1 s [LLD]. The value is clamped to the range 1–120 s.

### 3.6 Pagination helper

```python
async def iter_pages(client, status, start_page, *, priority, deadline_per_page_s) -> AsyncIterator[NdrPage]:
    page = start_page
    while page is not None:
        p = await client.list_ndr(status, page, priority=priority,
                                  deadline=Deadline.after(clock, deadline_per_page_s))
        yield p
        page = p.next_page
```

The caller decides how far to go (03 §3.3). The helper only follows `next_page`.

### 3.7 Eval key lifecycle

1. `POST /api/eval/conversations`: `register(conversation_id, secret)`. The `KeyRef` is shared by secret: the store is keyed internally by `lookup_hash(secret)`, never by the secret.
2. Each eval turn: `for_eval(conversation_id)`. A missing entry raises `EvalSessionExpired`, except where 05 §3.9 allows a turn without TMS access.
3. When the conversation is `CLOSED` and has no `pending` or `sent` write: `release`.
4. Every hour the web process runs `sweep_idle`, which drops entries idle for 7 days, and deletes expired `eval_key` rows.
5. The key is also sealed into `eval_key` at the start call. An eval message with no key in memory reads it back and registers it (DEV-032).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| 5xx on a read | Status ≥ 500 | Up to 3 retries with backoff (6–14% of reads failed, all recovered within 3 retries [Obs]). Then `TmsUnavailable`. | Caller-specific: poll tick retried next tick (03), eval start 502 (10), pincode reply asks to resend (05) |
| 5xx, timeout or dropped connection on a write | Status, or a network exception after the request was sent | `TmsTransient`. Write-back retries **with the same key** (08). | None, if a retry or the reconciliation settles it |
| 429 | Status 429 | Shared `blocked_until` for every process (own key) or the bucket (grader key). Reads wait and continue. Writes raise `TmsRateLimited` when the deadline can't absorb the wait. | Up to 33 s of waiting [Obs] |
| Deadline would pass while waiting for a slot | Admit loop | `TmsDeadline` | Eval: the honest "confirming" reply (HLD §3.3) |
| 409 or 422 | Status | `TmsRejected(code)` | Customer is asked again (08, 05) |
| 401 on our own key | Status | `TmsAuthError`. Alert `tms_auth_failed` [LLD]. | Polling and writes stop until the key is fixed |
| 401 on a grader key | Status | `TmsAuthError`, mapped to 401 `TMS_KEY_REJECTED` (HLD §4.1) | Grader sees the error |
| A 2xx body that doesn't fit the model | Pydantic error | `TmsProtocolError`. Logged with the path and the field name only. Alert `tms_schema_mismatch` [LLD]. | Treated like a failed call by the caller |
| Secret appears in an exception or repr | — | `SecretStr`, `KeyRef.__repr__`, and the logger's redaction filter (README §4) | — |
| Grader key not in memory and no unexpired stored key | `EvalKeyStore.get` and `EvalKeyRepo.use` return None | `EvalSessionExpired` (409) | Grader must call the start endpoint again |

## 5. Dependencies

- `httpx` (`AsyncClient(base_url=TMS_BASE_URL, http2=False)`), `pydantic`.
- Internal: `app.core` (clock, deadline, crypto), `app.db` (`RateRepo` for `PgRateLimiter`), `app.recorder` (alerts).
- Configuration: `TMS_BASE_URL`, `TMS_API_KEY`, `RATE_CEILING_P0`…`RATE_CEILING_P3` (HLD §4.13).

## 6. Test plan

**Unit** (fake transport via `httpx.MockTransport`, frozen clock)
- Reads: 5xx then 200 returns the item with 2 admits recorded; four 5xx raise `TmsUnavailable`; 429 with `Retry-After: 7` calls `block(7)` and does not count as an attempt; a missing `Retry-After` waits to the next minute plus 1 s.
- Writes: one attempt only; the `Idempotency-Key` header is present; the body bytes equal the canonical JSON; `idempotent-replay: true` sets `replayed`; a read timeout raises `TmsTransient`, not `TmsUnavailable`; 409 `OPTED_OUT` and 422 `BAD_DATE` raise `TmsRejected` with the code.
- Backoff: values stay within `[0, min(8, 0.5·2^(n−1))]`; it never sleeps past the deadline.
- `KeyRef` and every `TmsError` render without the secret (`repr`, `str`, a log record).
- Pagination stops at `next_page = null`.

**Integration** (PostgreSQL)
- `PgRateLimiter`: 40 concurrent P2 admits within one minute admit exactly 12; P0 admits continue to 27; the next minute resets; `block(30)` from process A makes process B wait; `blocked_until` never moves earlier.
- Restarting the limiter object keeps the count, because the state is in the database.

**Contract** (the fault-injecting fake TMS, also used by 08 and 05)
- The fake applies the rate limit per key with a fixed clock minute, returns random 5xx at a configured rate (5xx count against the window), and in "lost response" mode applies the write and then drops the connection. It replays the stored response for a repeated key.
- Run 500 mixed operations at a 15% fault rate. Assert our own count of requests per minute never exceeds 30, and no 429 occurs in steady state (HLD §5.1).

**Sandbox smoke** (manual, our own key, a few calls)
- `find_ndr` returns the item's own `status` when `awb` is given (H-check of HLD §4.1 [Obs n=1]).
- `check_pincode("41102")` is never sent: the format check stops it first (07).
