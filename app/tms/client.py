"""The only module that sends requests to the TMS (I1; LLD 02).

Reads are retried here. A write is attempted exactly once: Write-back owns write retries, always
with the same idempotency key.
"""

import json
import logging
import random
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, Literal, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import AlertKind, Priority, ReasonCode
from app.core.ids import tenant_ref_for
from app.db.pool import Database
from app.recorder.recorder import Recorder
from app.tms.errors import (
    EvalSessionExpired,
    TmsAuthError,
    TmsClientError,
    TmsDeadline,
    TmsError,
    TmsNoSlot,
    TmsNotFound,
    TmsProtocolError,
    TmsRateLimited,
    TmsRejected,
    TmsTransient,
    TmsUnavailable,
)
from app.tms.eval_keys import EvalKeyStore
from app.tms.limiter import DeadlineExceeded, PgRateLimiter, RateLimiter
from app.tms.models import (
    AddressBody,
    BadItem,
    FeedPage,
    KeyRef,
    NdrEnvelope,
    NdrItem,
    OptOutBody,
    PaymentModeBody,
    PincodeInfo,
    ReattemptBody,
    RtoBody,
    Shipment,
    ShipmentSnapshot,
    WriteResponse,
    canonical_json,
    read_item,
)

log = logging.getLogger(__name__)

PER_PAGE = 50
CONNECT_TIMEOUT_S = 3.0
READ_TIMEOUT_S = 10.0
BACKOFF_BASE_S = 0.5
BACKOFF_CAP_S = 8.0
RETRY_AFTER_RANGE_S = (1.0, 120.0)

_PINCODE = re.compile(r"[1-9][0-9]{5}")
_PATH_ID = re.compile(r"[A-Za-z0-9_\-]{1,64}")
_HEADER_SAFE = re.compile(r"[\x21-\x7e]+")
_TMS_CODE = re.compile(r"[A-Z0-9_]{1,40}")

M = TypeVar("M", bound=BaseModel)
AlertSink = Callable[[AlertKind, dict[str, str]], Awaitable[None]]


def make_http_client(base_url: str) -> httpx.AsyncClient:
    """One per process. Proxy and netrc settings from the environment are ignored."""
    return httpx.AsyncClient(base_url=base_url, http2=False, trust_env=False)


def recorder_alerts(db: Database, recorder: Recorder) -> AlertSink:
    async def raise_alert(kind: AlertKind, detail: dict[str, str]) -> None:
        async with db.tx() as tx:
            await recorder.raise_alert(tx, kind, detail)

    return raise_alert


def backoff(attempt: int, rng: random.Random) -> float:
    """Full jitter: base 0.5 s, factor 2, cap 8 s. ``attempt`` starts at 1."""
    return rng.uniform(0, min(BACKOFF_CAP_S, BACKOFF_BASE_S * 2 ** (attempt - 1)))


def parse_retry_after(value: str | None, now: datetime) -> float:
    """Seconds to wait, from whole seconds or an HTTP date, within 1 to 120.

    Without a readable value: until the next minute boundary, plus 1 s.
    """
    seconds: float | None = None
    text = (value or "").strip()
    if re.fullmatch(r"[0-9]{1,9}", text):
        seconds = float(text)
    elif text:
        try:
            seconds = (parsedate_to_datetime(text) - now).total_seconds()
        except (TypeError, ValueError):
            seconds = None
    if seconds is None:
        boundary = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
        seconds = (boundary - now).total_seconds() + 1
    low, high = RETRY_AFTER_RANGE_S
    return min(high, max(low, seconds))


def _tms_code(response: httpx.Response) -> str | None:
    """``error.code`` from the envelope. The TMS message is never read: it may hold customer data."""
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) and _TMS_CODE.fullmatch(code) else None


def _classify(response: httpx.Response) -> TmsError:
    status = response.status_code
    if status in (409, 422):
        return TmsRejected(status, _tms_code(response) or "UNKNOWN")
    if status in (401, 403):
        return TmsAuthError(f"the TMS refused the key: {status}")
    if status == 404:
        return TmsNotFound("not found")
    return TmsClientError(status, _tms_code(response))


class TmsClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        key: KeyRef,
        limiter: RateLimiter,
        clock: Clock,
        *,
        read_retries: int = 3,
        alerts: AlertSink | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._http = http
        self.key = key
        self._limiter = limiter
        self.clock = clock
        self._read_retries = read_retries
        self._alerts = alerts
        self._rng = rng or random.Random()

    def __repr__(self) -> str:
        return f"TmsClient({self.key.label})"

    # Reads.

    async def list_ndr(
        self,
        status: Literal["open", "closed"],
        page: int,
        *,
        priority: Priority,
        deadline: Deadline,
    ) -> FeedPage:
        """A record that cannot be read is a BadItem in its place; the others are intact."""
        params = {"status": status, "page": page, "per_page": PER_PAGE}
        found = await self._read(NdrEnvelope, "/v1/ndr", "/v1/ndr", priority, deadline, params)
        items = [read_item(raw) for raw in found.data]
        return FeedPage(items, found.page, found.total, found.next_page)

    async def find_ndr(
        self, awb: str, *, ndr_id: str | None = None, priority: Priority, deadline: Deadline
    ) -> NdrItem | None:
        """One NDR of an AWB, with its own ``status``: the one named, else the open one, else the
        first. The TMS ignores a status filter here."""
        page = await self._read(NdrEnvelope, "/v1/ndr", "/v1/ndr", priority, deadline, {"awb": awb})
        mine = [r for r in page.data if isinstance(r, dict) and r.get("awb") == awb]
        if ndr_id is not None:
            mine = [r for r in mine if r.get("ndr_id") == ndr_id]
        mine.sort(key=lambda r: r.get("status") == "closed")  # stable: open ones first
        if not mine:
            return None
        item = read_item(mine[0])
        if isinstance(item, BadItem):
            raise await self._mismatch("NdrItem", "/v1/ndr", item.field)
        return item

    async def get_shipment(self, awb: str, *, priority: Priority, deadline: Deadline) -> Shipment:
        template = "/v1/shipments/{awb}"
        return await self._read(Shipment, template, self._path(template, awb), priority, deadline)

    async def check_pincode(self, pincode: str, *, deadline: Deadline) -> PincodeInfo:
        """``pincode`` must already be six digits, not starting with 0 (LLD 07 section 3.3)."""
        if not _PINCODE.fullmatch(pincode):
            raise ValueError("not a well-formed pincode")  # the message never holds the input
        return await self._read(
            PincodeInfo, "/v1/pincodes/{pincode}", f"/v1/pincodes/{pincode}", Priority.P0, deadline
        )

    # Writes: one attempt each.

    async def reattempt(
        self, awb: str, body: ReattemptBody, *, idempotency_key: str, deadline: Deadline
    ) -> WriteResponse:
        return await self._write("/v1/shipments/{awb}/reattempt", awb, body, idempotency_key, deadline)

    async def update_address(
        self, awb: str, body: AddressBody, *, idempotency_key: str, deadline: Deadline
    ) -> WriteResponse:
        return await self._write("/v1/shipments/{awb}/address", awb, body, idempotency_key, deadline)

    async def switch_prepaid(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse:
        template = "/v1/shipments/{awb}/payment-mode"
        return await self._write(template, awb, PaymentModeBody(), idempotency_key, deadline)

    async def rto(
        self, awb: str, body: RtoBody, *, idempotency_key: str, deadline: Deadline
    ) -> WriteResponse:
        return await self._write("/v1/shipments/{awb}/rto", awb, body, idempotency_key, deadline)

    async def opt_out(self, awb: str, *, idempotency_key: str, deadline: Deadline) -> WriteResponse:
        template = "/v1/shipments/{awb}/opt-out"
        return await self._write(template, awb, OptOutBody(), idempotency_key, deadline)

    # Set-up and tests only.

    async def register_webhook(self, url: str, *, deadline: Deadline | None = None) -> None:
        content = json.dumps({"url": url}).encode()
        await self._post("/v1/webhooks", "/v1/webhooks", content, Priority.P3, deadline or self._setup())

    async def create_test_ndr(
        self,
        reason_code: ReasonCode,
        language: str,
        customer_name: str,
        *,
        deadline: Deadline | None = None,
    ) -> NdrItem:
        body = {"reason_code": reason_code.value, "language": language, "customer_name": customer_name}
        content = json.dumps(body).encode()
        path = "/v1/sandbox/ndr"
        response = await self._post(path, path, content, Priority.P3, deadline or self._setup())
        return await self._parse(NdrItem, path, response)

    # Internals.

    def _setup(self) -> Deadline:
        return Deadline.after(self.clock, 60)

    def _path(self, template: str, awb: str) -> str:
        # An AWB can come from an eval request: it must not be able to change the path.
        if not _PATH_ID.fullmatch(awb):
            raise TmsNotFound("not an AWB")
        return template.replace("{awb}", quote(awb, safe=""))

    def _headers(self) -> dict[str, str]:
        secret = self.key.secret.get_secret_value()
        if not _HEADER_SAFE.fullmatch(secret):  # httpx would quote the value in its own error
            raise TmsAuthError("the key has characters that cannot be sent")
        return {"Authorization": f"Bearer {secret}"}

    async def _send(
        self,
        method: str,
        template: str,
        path: str,
        priority: Priority,
        deadline: Deadline,
        *,
        attempt: int = 1,
        headers: Mapping[str, str] | None = None,
        **request: Any,
    ) -> httpx.Response | None:
        """One admitted request. None when no response arrived."""
        all_headers = {**self._headers(), **(headers or {})}
        if deadline.expired():
            raise TmsDeadline("deadline passed")
        if isinstance(await self._limiter.admit(self.key, priority, deadline), DeadlineExceeded):
            raise TmsNoSlot("no rate-limit slot before the deadline")
        timeout = httpx.Timeout(
            connect=deadline.cap(CONNECT_TIMEOUT_S),
            read=deadline.cap(READ_TIMEOUT_S),
            write=deadline.cap(CONNECT_TIMEOUT_S),
            pool=deadline.cap(CONNECT_TIMEOUT_S),
        )
        started = self.clock.monotonic()
        try:
            response = await self._http.request(method, path, headers=all_headers, timeout=timeout, **request)
        except httpx.RequestError:
            response = None  # the exception holds the request, so it goes no further
        log.info(
            "tms.request",
            extra={
                "method": method,
                "path_template": template,
                "http_status": None if response is None else response.status_code,
                "latency_ms": round((self.clock.monotonic() - started) * 1000),
                "attempt": attempt,
                "priority": int(priority),
                "tenant_ref": self.key.tenant_ref,
            },
        )
        return response

    async def _block(self, response: httpx.Response) -> float:
        retry_after = parse_retry_after(response.headers.get("retry-after"), self.clock.now())
        await self._limiter.block(self.key, retry_after)
        return retry_after

    async def _read(
        self,
        model: type[M],
        template: str,
        path: str,
        priority: Priority,
        deadline: Deadline,
        params: Mapping[str, str | int] | None = None,
    ) -> M:
        failures = 0
        while True:
            response = await self._send(
                "GET", template, path, priority, deadline, attempt=failures + 1, params=params
            )
            if response is not None:
                if response.is_success:
                    return await self._parse(model, template, response)
                if response.status_code == 429:  # waits in the limiter; not counted as an attempt
                    await self._block(response)
                    continue
                if response.status_code < 500:
                    raise await self._refused(template, response)
            failures += 1
            if failures > self._read_retries:
                raise TmsUnavailable("the TMS did not answer")
            delay = backoff(failures, self._rng)
            if not deadline.fits(delay):
                raise TmsDeadline("no time left to retry")
            await self.clock.sleep(delay)

    async def _post(
        self,
        template: str,
        path: str,
        content: bytes,
        priority: Priority,
        deadline: Deadline,
        idempotency_key: str | None = None,
    ) -> httpx.Response:
        """One attempt (LLD 02 section 3.4). Returns only a 2xx response."""
        headers = {"Content-Type": "application/json"}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        response = await self._send(
            "POST", template, path, priority, deadline, headers=headers, content=content
        )
        if response is None or response.status_code >= 500:
            raise TmsTransient("the outcome of the write is unknown")
        if response.status_code == 429:
            raise TmsRateLimited(await self._block(response))
        if not response.is_success:
            raise await self._refused(template, response)
        return response

    async def _write(
        self, template: str, awb: str, body: BaseModel, idempotency_key: str, deadline: Deadline
    ) -> WriteResponse:
        if not idempotency_key:
            raise ValueError("a write needs an idempotency key")  # the TMS would not dedupe
        response = await self._post(
            template,
            self._path(template, awb),
            canonical_json(body),
            Priority.P0,
            deadline,
            idempotency_key,
        )
        try:
            snapshot = await self._parse(ShipmentSnapshot, template, response)
        except TmsProtocolError:
            snapshot = None  # a 2xx means applied, whatever the body says
        replayed = response.headers.get("idempotent-replay", "").lower() == "true"
        return WriteResponse(snapshot, replayed, response.status_code)

    async def _parse(self, model: type[M], template: str, response: httpx.Response) -> M:
        field = "body"
        try:
            return model.model_validate(response.json())
        except ValidationError as exc:
            field = ".".join(str(part) for part in exc.errors()[0]["loc"]) or "body"
        except ValueError:  # not JSON
            pass
        raise await self._mismatch(model.__name__, template, field)

    async def _mismatch(self, model: str, template: str, field: str) -> TmsProtocolError:
        field = re.sub(r"[^A-Za-z0-9_.]", "_", field)[:64]
        log.error("tms.schema_mismatch", extra={"path_template": template, "code": field})
        await self._alert(AlertKind.TMS_SCHEMA_MISMATCH, {"model": model, "field": field})
        return TmsProtocolError(f"unexpected response: {model}.{field}")

    async def _refused(self, template: str, response: httpx.Response) -> TmsError:
        error = _classify(response)
        if isinstance(error, TmsAuthError) and self.key.kind == "own":
            log.error(
                "tms.auth_failed",
                extra={"path_template": template, "http_status": response.status_code},
            )
            await self._alert(AlertKind.TMS_AUTH_FAILED, {"tenant_ref": self.key.tenant_ref})
        return error

    async def _alert(self, kind: AlertKind, detail: dict[str, str]) -> None:
        if self._alerts is None:
            return
        try:
            await self._alerts(kind, detail)
        except Exception:  # an alert must not hide the result of the call
            log.exception("tms.alert_failed", extra={"kind": kind})


async def iter_pages(
    client: TmsClient,
    status: Literal["open", "closed"],
    start_page: int,
    *,
    priority: Priority,
    deadline_per_page_s: float,
) -> AsyncIterator[FeedPage]:
    """Follows ``next_page``. The caller decides how far to go."""
    page: int | None = start_page
    while page is not None:
        result = await client.list_ndr(
            status,
            page,
            priority=priority,
            deadline=Deadline.after(client.clock, deadline_per_page_s),
        )
        yield result
        page = result.next_page


class TmsClientFactory:
    """Clients for our own key and for graders' keys. ``http`` comes from make_http_client."""

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient,
        db: Database,
        clock: Clock,
        eval_keys: EvalKeyStore | None = None,
        *,
        alerts: AlertSink | None = None,
    ) -> None:
        self._settings = settings
        self._http = http
        self._clock = clock
        self._eval_keys = eval_keys
        self._alerts = alerts
        self._own_limiter = PgRateLimiter(db, clock, settings.rate_ceilings)

    def own(self) -> TmsClient:
        """Raises ConfigError when TMS_API_KEY is not set."""
        secret = self._settings.require("tms_api_key")
        ref = tenant_ref_for(secret)
        key = KeyRef("own", f"own:{ref}", ref, secret)
        return TmsClient(self._http, key, self._own_limiter, self._clock, alerts=self._alerts)

    def for_eval(self, conversation_id: str) -> TmsClient:
        """Raises EvalSessionExpired when the grader's key is not in memory."""
        store = self._eval_keys  # None in the worker, which never holds grader keys
        key = None if store is None else store.get(conversation_id)
        if key is None:
            raise EvalSessionExpired("the eval session has expired")
        limiter = store.limiter_for(conversation_id)
        return TmsClient(self._http, key, limiter, self._clock, alerts=self._alerts)
