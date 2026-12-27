"""The TMS client over a fake transport (LLD 02 section 6). No network, frozen time."""

import io
import json
import logging
import random
import traceback

import httpx
import pytest
from pydantic import SecretStr

from app.core.deadline import Deadline
from app.core.enums import AlertKind, Priority, Slot
from app.core.logging import JsonFormatter
from app.tms.client import TmsClient, backoff, iter_pages, parse_retry_after
from app.tms.errors import (
    TmsAuthError,
    TmsClientError,
    TmsDeadline,
    TmsNoSlot,
    TmsNotFound,
    TmsProtocolError,
    TmsRateLimited,
    TmsRejected,
    TmsTransient,
    TmsUnavailable,
)
from app.tms.limiter import Admitted, DeadlineExceeded
from app.tms.models import (
    AddressBody,
    BadItem,
    KeyRef,
    NdrItem,
    ReattemptBody,
    RtoBody,
    canonical_json,
)

SECRET = "tms-test-secret-not-real-123"
KEY = KeyRef("own", "own:abcd1234", "abcd1234", SecretStr(SECRET))
BODY = ReattemptBody(date="2026-12-26", slot=Slot.MORNING, note="Customer confirmed")


class RecordingLimiter:
    def __init__(self, full: bool = False) -> None:
        self.admits: list[Priority] = []
        self.blocks: list[float] = []
        self.full = full

    async def admit(self, key, cls, deadline):
        if self.full:
            return DeadlineExceeded(30.0)
        self.admits.append(cls)
        return Admitted(deadline.clock.now(), len(self.admits))

    async def block(self, key, retry_after_s):
        self.blocks.append(retry_after_s)


class Transport:
    """Plays a script: a Response, or an exception type to raise."""

    def __init__(self, *script) -> None:
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        step = self.script.pop(0)
        if isinstance(step, type) and issubclass(step, Exception):
            raise step(f"boom {request.headers.get('authorization')}", request=request)
        return step


def reply(status: int = 200, body=None, **headers) -> httpx.Response:
    return httpx.Response(status, json=body if body is not None else {}, headers=headers)


def error(status: int, code: str) -> httpx.Response:
    return reply(status, {"error": {"code": code, "message": "a message"}})


SHIPMENT = {
    "awb": "AWB1",
    "brand": "Plum",
    "status": "NDR",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {"line1": "1, Test Lane", "city": "Pune", "pincode": "411021"},
    "next_attempt": None,
    "opted_out": False,
    "timeline": [{"at": "2026-12-23T10:00:00.000Z", "event": "DELIVERY_FAILED", "detail": "x"}],
    "a_new_field": 1,
}
# A write response has no brand, amount or timeline.
SNAPSHOT = {k: v for k, v in SHIPMENT.items() if k not in ("brand", "cod_amount", "timeline")}


def ndr(awb: str = "AWB1", **extra) -> dict:
    return {
        "ndr_id": "NDR1",
        "awb": awb,
        "brand": "Plum",
        "reason_code": "ADDRESS_ISSUE",
        "courier_remark": None,
        "attempt_no": 1,
        "attempted_at": "2026-12-23T10:00:00.000Z",
        "payment_mode": "COD",
        "cod_amount": 399,
        "customer": {"name": "Test Person", "phone": "9000000000", "preferred_language": None},
        "address": {"line1": "1, Test Lane", "city": "Pune", "pincode": "411021"},
        "items": [{"sku": "S1", "name": "Kurta", "qty": 1}],
        **extra,
    }


def page(number: int, next_page: int | None, *items) -> dict:
    return {"data": list(items), "page": number, "per_page": 50, "total": 2, "next_page": next_page}


@pytest.fixture
def make(clock):
    def build(*script, limiter=None, key=KEY, alerts=None):
        transport = Transport(*script)
        limiter = limiter or RecordingLimiter()
        http = httpx.AsyncClient(transport=httpx.MockTransport(transport), base_url="http://tms")
        client = TmsClient(http, key, limiter, clock, alerts=alerts, rng=random.Random(1))
        return client, transport, limiter

    return build


@pytest.fixture
def deadline(clock) -> Deadline:
    return Deadline.after(clock, 35)


async def read(client, deadline):
    return await client.get_shipment("AWB1", priority=Priority.P1, deadline=deadline)


async def write(client, deadline):
    return await client.reattempt("AWB1", BODY, idempotency_key="idem-1", deadline=deadline)


# Reads


async def test_read_retries_a_5xx_and_admits_each_attempt(make, deadline, clock):
    client, transport, limiter = make(reply(500), reply(200, SHIPMENT))
    shipment = await read(client, deadline)
    assert shipment.brand == "Plum" and shipment.timeline[0].event == "DELIVERY_FAILED"
    assert limiter.admits == [Priority.P1, Priority.P1]
    assert len(clock.sleeps) == 1 and 0 <= clock.sleeps[0] <= 0.5
    assert transport.requests[0].headers["authorization"] == f"Bearer {SECRET}"


async def test_four_5xx_raise_unavailable(make, deadline):
    client, transport, _ = make(*[reply(503)] * 4)
    with pytest.raises(TmsUnavailable):
        await read(client, deadline)
    assert len(transport.requests) == 4


@pytest.mark.parametrize(
    "failure", [httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError, httpx.ReadError]
)
async def test_read_retries_network_failures(make, deadline, failure):
    client, _, _ = make(failure, reply(200, SHIPMENT))
    assert (await read(client, deadline)).awb == "AWB1"


async def test_429_blocks_and_is_not_an_attempt(make, deadline):
    script = [reply(429, **{"retry-after": "7"}), *[reply(500)] * 3, reply(200, SHIPMENT)]
    client, _, limiter = make(*script)
    await read(client, deadline)
    assert limiter.blocks == [7.0]
    assert len(limiter.admits) == 5


async def test_missing_retry_after_waits_to_the_next_minute_plus_one(make, deadline, clock):
    clock.advance(20)
    client, _, limiter = make(reply(429), reply(200, SHIPMENT))
    await read(client, deadline)
    assert limiter.blocks == [41.0]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("7", 7), ("0", 1), ("999", 120), ("Thu, 24 Dec 2026 06:00:09 GMT", 9), ("soon", 61), (None, 61)],
)
def test_retry_after_forms(clock, value, expected):
    assert parse_retry_after(value, clock.now()) == expected


def test_backoff_stays_in_bounds():
    rng = random.Random(7)
    for attempt in range(1, 9):
        top = min(8, 0.5 * 2 ** (attempt - 1))
        values = [backoff(attempt, rng) for _ in range(500)]
        assert 0 <= min(values) and top * 0.9 < max(values) <= top


@pytest.mark.parametrize("seconds", [0.05, 0.3, 1.0, 3.0])
async def test_backoff_never_sleeps_past_the_deadline(make, clock, seconds):
    for _ in range(20):
        client, _, _ = make(*[reply(500)] * 4)
        deadline = Deadline.after(clock, seconds)
        with pytest.raises((TmsUnavailable, TmsDeadline)):
            await read(client, deadline)
        assert clock.monotonic() < deadline.at


async def test_no_slot_and_expired_deadline_send_nothing(make, clock, deadline):
    client, transport, _ = make(limiter=RecordingLimiter(full=True))
    with pytest.raises(TmsDeadline):
        await read(client, deadline)
    with pytest.raises(TmsDeadline):
        await write(client, deadline)
    client, transport2, limiter = make()
    with pytest.raises(TmsDeadline):
        await write(client, Deadline.after(clock, 0))
    assert transport.requests == transport2.requests == limiter.admits == []


async def test_timeouts_are_capped_by_the_deadline(make, clock):
    client, transport, _ = make(reply(200, SHIPMENT))
    await read(client, Deadline.after(clock, 2))
    assert transport.requests[0].extensions["timeout"] == {
        "connect": 2,
        "read": 2,
        "write": 2,
        "pool": 2,
    }


async def test_find_ndr_and_pagination(make, deadline):
    client, transport, _ = make(
        reply(200, page(1, None, ndr(status="closed"))),
        reply(200, page(1, None)),
        reply(200, page(1, 2, ndr())),
        reply(200, page(2, None, ndr("AWB2"))),
    )
    found = await client.find_ndr("AWB1", priority=Priority.P1, deadline=deadline)
    assert found.status == "closed" and found.reason_code == "ADDRESS_ISSUE"
    assert dict(transport.requests[0].url.params) == {"awb": "AWB1"}
    assert await client.find_ndr("AWB1", priority=Priority.P1, deadline=deadline) is None
    pages = [p async for p in iter_pages(client, "open", 1, priority=Priority.P2, deadline_per_page_s=60)]
    assert [p.page for p in pages] == [1, 2]
    assert dict(transport.requests[3].url.params) == {"status": "open", "page": "2", "per_page": "50"}


async def test_find_ndr_picks_the_one_named_or_the_open_one(make, deadline):
    two = page(1, None, ndr(status="closed"), ndr(ndr_id="NDR2", status="open"))
    client, _, _ = make(*[reply(200, two) for _ in range(4)])

    async def find(awb="AWB1", **which):
        found = await client.find_ndr(awb, priority=Priority.P1, deadline=deadline, **which)
        return found and found.ndr_id

    assert await find() == "NDR2"
    assert await find(ndr_id="NDR1") == "NDR1"
    assert await find(ndr_id="NDR3") is None
    assert await find("AWB9") is None


async def test_one_bad_record_does_not_hide_the_others(make, deadline):
    no_id, no_phone = ndr("AWB4"), ndr("AWB5", ndr_id="NDR5", customer={"name": "Private Name"})
    del no_id["ndr_id"]
    speaks = {"name": "A", "phone": "9000000000"}
    records = [
        ndr(reason_code="CUSTOMER_UNAVAILABLE"),
        ndr("AWB2", ndr_id="odd id"),
        no_id,
        no_phone,
        ndr("AWB6", ndr_id="NDR6", courier_remark="nul \x00"),
        "not a record",
        ndr("AWB7", ndr_id="NDR7", reason_code=None),
        ndr("AWB8", ndr_id="ODD.8", customer=speaks | {"preferred_language": "fr"}),
        ndr("AWB9", ndr_id="NDR9", customer=speaks | {"preferred_language": 7}),
    ]
    client, _, _ = make(reply(200, page(1, 2, *records)))
    found = await client.list_ndr("open", 1, priority=Priority.P1, deadline=deadline)
    assert (found.page, found.total, found.next_page) == (1, 2, 2)
    good = [i for i in found.items if not isinstance(i, BadItem)]
    assert [(i.ndr_id, i.reason_code, i.customer.preferred_language) for i in good] == [
        ("NDR1", "CUSTOMER_UNAVAILABLE", None),
        ("NDR7", "", None),
        ("ODD.8", "ADDRESS_ISSUE", "fr"),
        ("NDR9", "ADDRESS_ISSUE", None),
    ]
    bad = [i for i in found.items if isinstance(i, BadItem)]
    assert [(i.ndr_id, i.field) for i in bad] == [
        (None, "ndr_id"),
        (None, "ndr_id"),
        ("NDR5", "customer.phone"),
        ("NDR6", "text"),
        (None, "record"),
    ]
    assert bad[2].raw == no_phone
    assert "Private Name" not in repr(found) and "9000000000" not in repr(found)


async def test_an_answer_that_is_not_a_page_is_an_error(make, deadline):
    whole = page(1, None, ndr())
    for missing in ("data", "total", "next_page"):
        client, _, _ = make(reply(200, {k: v for k, v in whole.items() if k != missing}))
        with pytest.raises(TmsProtocolError):
            await client.list_ndr("open", 1, priority=Priority.P1, deadline=deadline)


async def test_no_slot_is_told_apart_from_a_slow_answer(make, clock):
    client, transport, _ = make(limiter=RecordingLimiter(full=True))
    with pytest.raises(TmsNoSlot):
        await read(client, Deadline.after(clock, 5))
    with pytest.raises(TmsDeadline) as caught:
        await read(client, Deadline.after(clock, 0))
    assert not isinstance(caught.value, TmsNoSlot) and transport.requests == []


async def test_bad_pincode_and_bad_awb_are_never_sent(make, deadline):
    client, transport, limiter = make()
    for bad in ["41102", "4110211", "011021", "41102a", "411 021", "४११०२१", "411021\n"]:
        with pytest.raises(ValueError):
            await client.check_pincode(bad, deadline=deadline)
    for bad in ["..", "a/b", "AWB1?x=1", ""]:
        with pytest.raises(TmsNotFound):
            await client.get_shipment(bad, priority=Priority.P0, deadline=deadline)
    assert transport.requests == limiter.admits == []


async def test_schema_mismatch_alerts_without_the_data(make, deadline, caplog):
    alerts = []

    async def sink(kind, detail):
        alerts.append((kind, detail))

    broken = ndr(customer={"name": "Private Name", "phone": 9000000000})
    client, _, _ = make(reply(200, page(1, None, broken)), alerts=sink)
    with pytest.raises(TmsProtocolError) as caught:
        await client.find_ndr("AWB1", priority=Priority.P1, deadline=deadline)
    assert alerts == [(AlertKind.TMS_SCHEMA_MISMATCH, {"model": "NdrItem", "field": "customer.phone"})]
    everything = "".join(traceback.format_exception(caught.value)) + caplog.text
    assert "Private Name" not in everything and "9000000000" not in everything


async def test_a_failing_alert_does_not_hide_the_error(make, deadline):
    async def sink(kind, detail):
        raise RuntimeError("database down")

    client, _, _ = make(reply(401), alerts=sink)
    with pytest.raises(TmsAuthError):
        await read(client, deadline)


@pytest.mark.parametrize(("kind", "count"), [("own", 1), ("eval", 0)])
async def test_only_our_own_key_raises_the_auth_alert(make, deadline, kind, count):
    alerts = []

    async def sink(alert, detail):
        alerts.append(alert)

    client, _, _ = make(reply(401), key=KeyRef(kind, "k", "abcd1234", SecretStr(SECRET)), alerts=sink)
    with pytest.raises(TmsAuthError):
        await read(client, deadline)
    assert len(alerts) == count


# Writes


async def test_write_sends_canonical_bytes_once(make, deadline):
    body = AddressBody(line1="  12,  Hill  Road ", landmark="Cafe\u0301", city="Pune", pincode="411021")
    client, transport, limiter = make(reply(200, SNAPSHOT))
    result = await client.update_address("AWB1", body, idempotency_key="idem-7", deadline=deadline)
    request = transport.requests[0]
    assert request.content == canonical_json(body)
    assert request.content.decode() == (
        '{"city":"Pune","landmark":"Caf\u00e9","line1":"12, Hill Road","pincode":"411021"}'
    )
    assert request.headers["idempotency-key"] == "idem-7"
    assert request.headers["content-type"] == "application/json"
    assert (request.method, request.url.path) == ("POST", "/v1/shipments/AWB1/address")
    assert result.shipment.status == "NDR" and not result.replayed and result.http_status == 200
    assert limiter.admits == [Priority.P0]


async def test_the_five_writes_use_their_paths_and_bodies(make, deadline):
    client, transport, _ = make(*[reply(200, SNAPSHOT) for _ in range(4)])
    args = {"idempotency_key": "k", "deadline": deadline}
    await client.reattempt("AWB1", BODY, **args)
    await client.switch_prepaid("AWB1", **args)
    await client.rto("AWB1", RtoBody(reason="confirmed"), **args)
    await client.opt_out("AWB1", **args)
    assert [(r.url.path.rsplit("/", 1)[1], json.loads(r.content)) for r in transport.requests] == [
        ("reattempt", {"date": "2026-12-26", "note": "Customer confirmed", "slot": "morning"}),
        ("payment-mode", {"mode": "prepaid"}),
        ("rto", {"reason": "confirmed"}),
        ("opt-out", {}),
    ]


async def test_replay_and_unreadable_2xx_count_as_applied(make, deadline):
    client, _, _ = make(reply(200, SNAPSHOT, **{"idempotent-replay": "true"}), httpx.Response(200, text="ok"))
    assert (await write(client, deadline)).replayed
    result = await write(client, deadline)
    assert result.shipment is None and result.http_status == 200


@pytest.mark.parametrize(
    "outcome", [reply(500), reply(502), httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError]
)
async def test_unknown_write_outcome_is_transient_and_not_retried(make, deadline, outcome):
    client, transport, _ = make(outcome)
    with pytest.raises(TmsTransient) as caught:
        await write(client, deadline)
    assert len(transport.requests) == 1
    assert SECRET not in "".join(traceback.format_exception(caught.value))


async def test_write_429_blocks_and_raises(make, deadline):
    client, transport, limiter = make(reply(429, **{"retry-after": "12"}))
    with pytest.raises(TmsRateLimited) as caught:
        await write(client, deadline)
    assert caught.value.retry_after_s == 12 and limiter.blocks == [12.0] and len(transport.requests) == 1


@pytest.mark.parametrize(("status", "code"), [(409, "OPTED_OUT"), (422, "BAD_DATE"), (422, "BAD_SLOT")])
async def test_rejections_carry_the_tms_code(make, deadline, status, code):
    client, _, _ = make(error(status, code))
    with pytest.raises(TmsRejected) as caught:
        await write(client, deadline)
    assert (caught.value.http_status, caught.value.tms_code) == (status, code)


@pytest.mark.parametrize(
    ("status", "expected"),
    [(400, TmsClientError), (401, TmsAuthError), (403, TmsAuthError), (404, TmsNotFound)],
)
async def test_other_statuses(make, deadline, status, expected):
    client, transport, _ = make(error(status, "X"), error(status, "X"))
    with pytest.raises(expected):
        await write(client, deadline)
    with pytest.raises(expected):
        await read(client, deadline)
    assert len(transport.requests) == 2


async def test_a_write_needs_an_idempotency_key(make, deadline):
    client, transport, _ = make()
    with pytest.raises(ValueError):
        await client.opt_out("AWB1", idempotency_key="", deadline=deadline)
    assert transport.requests == []


# Secrets


async def test_the_key_never_appears_in_repr_errors_or_logs(make, deadline, clock):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter("test"))
    logger = logging.getLogger("app.tms")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    seen = [repr(KEY), str(KEY), repr(make()[0])]
    scripts = [
        [error(401, "X")],
        [error(422, "BAD_DATE")],
        [httpx.ReadTimeout],
        [httpx.ConnectError],
        [error(429, "RATE_LIMITED")],
        [reply(500)],
        [httpx.Response(200, text=f"{SECRET}")],
    ]
    try:
        for script in scripts:
            client, _, _ = make(*script)
            try:
                await write(client, deadline)
            except Exception as exc:
                seen += [repr(exc), str(exc), "".join(traceback.format_exception(exc))]
        client, _, _ = make(*[httpx.ConnectError] * 4)
        with pytest.raises(TmsUnavailable) as caught:
            await read(client, deadline)
        seen += [repr(caught.value), "".join(traceback.format_exception(caught.value))]
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
    assert "tms.request" in stream.getvalue()
    assert SECRET not in "\n".join(seen) + stream.getvalue()


@pytest.mark.parametrize("secret", ["has a space", "line\nbreak", "non-ascii-\u00e9"])
async def test_an_unsendable_key_is_refused_without_being_quoted(make, deadline, secret):
    key = KeyRef("eval", "eval:x", "x", SecretStr(secret))
    client, transport, limiter = make(key=key)
    with pytest.raises(TmsAuthError) as caught:
        await read(client, deadline)
    assert secret not in "".join(traceback.format_exception(caught.value))
    assert transport.requests == limiter.admits == []


@pytest.mark.parametrize(
    "written,stored", [("cod", "COD"), ("Cod ", "COD"), ("COD", "COD"), ("Prepaid", "Prepaid")]
)
def test_cash_on_delivery_is_read_in_any_case(written, stored):
    assert NdrItem.model_validate(ndr(payment_mode=written)).payment_mode == stored
