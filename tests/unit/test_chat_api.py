"""The chat routes, the SSE streams and the metric helpers: repositories faked, no database."""

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI, Request
from pydantic import SecretStr

from app.api import chat
from app.api.errors import add_error_handlers
from app.api.metrics import BadRange, _by_outcome, _cost, metrics_router, parse_moment
from app.api.sse import EventStream, SseHubs, stream_router
from app.config import Settings
from app.core.clock import IST
from app.core.crypto import Crypto
from app.core.enums import Outcome
from app.core.errors import AppError
from app.db.repos.metrics import RESCUED, RESOLVED

KEY = SecretStr("A" * 43 + "=")


class FakeDb:
    @asynccontextmanager
    async def tx(self):
        yield None


class Store:
    """Sessions, thread owners and what the router was asked to do."""

    def __init__(self) -> None:
        self.sessions: dict[bytes, object] = {}
        self.owners: dict[str, bytes] = {}
        self.accepted: list = []
        self.read: list = []


@pytest.fixture
def store(monkeypatch) -> Store:
    store = Store()

    class Sessions:
        async def create_customer(self, tx, token_hash, tenant_ref, phone_hash, expires_at):
            store.sessions[token_hash] = chat.CustomerSessionRow(
                tenant_ref=tenant_ref, phone_hash=phone_hash, expires_at=expires_at
            )

        async def customer_for(self, tx, token_hash, now):
            row = store.sessions.get(token_hash)
            return row if row and row.expires_at > now else None

        async def delete_customer(self, tx, token_hash):
            store.sessions.pop(token_hash, None)

    class Chats:
        async def threads(self, tx, tenant_ref, phone_hash):
            return [
                chat.ThreadRow(
                    id=tid, brand="Plum", item="Kurta", open=True, last_text=None, last_at=None, unread=0
                )
                for tid, owner in store.owners.items()
                if owner == phone_hash
            ]

        async def owns(self, tx, conversation_id, tenant_ref, phone_hash):
            return store.owners.get(conversation_id) == phone_hash

    class Messages:
        async def list_visible(self, tx, conversation_id, *, after=None, limit=100):
            return []

    monkeypatch.setattr(chat, "SessionRepo", Sessions)
    monkeypatch.setattr(chat, "ChatRepo", Chats)
    monkeypatch.setattr(chat, "MessageRepo", Messages)
    return store


class Inbound:
    def __init__(self, store: Store) -> None:
        self.store = store

    async def accept(self, msg):
        self.store.accepted.append(msg)
        return "M1"

    async def mark_read(self, conversation_id, up_to, at):
        self.store.read.append((conversation_id, up_to))


def settings() -> Settings:
    return Settings(tms_api_key=SecretStr("fake-own-key"), _env_file=None)


@pytest.fixture
def app(store, clock) -> FastAPI:
    app = FastAPI()
    add_error_handlers(app)
    hubs = SseHubs(FakeDb())
    app.include_router(chat.chat_router(FakeDb(), settings(), Crypto(KEY), clock, Inbound(store), hubs))
    return app


def client(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="https://test")


async def sign_in(http: httpx.AsyncClient, phone: str) -> httpx.Response:
    return await http.post("/api/chat/login", json={"phone": phone})


@pytest.mark.parametrize(
    "phone", ["9876543210", "+91 98765 43210", "09876543210", "919876543210", "(98765) 43210"]
)
async def test_the_ways_of_writing_one_number_give_one_session_phone(app, store, phone) -> None:
    async with client(app) as http:
        response = await sign_in(http, phone)
    assert response.status_code == 204
    [session] = store.sessions.values()
    assert session.phone_hash == Crypto(KEY).lookup_hash("919876543210")
    assert len(session.tenant_ref) == 8


@pytest.mark.parametrize("phone", ["12345", "5876543210", "98765abc10", "", "99999999999999"])
async def test_a_bad_phone_is_a_422(app, store, phone) -> None:
    async with client(app) as http:
        response = await sign_in(http, phone)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "BAD_PHONE"
    assert not store.sessions


async def test_the_cookie_is_locked_down_and_expires_after_seven_days(app, clock) -> None:
    async with client(app) as http:
        cookie = (await sign_in(http, "9876543210")).headers["set-cookie"]
        for part in ("ndr_chat=", "HttpOnly", "Secure", "SameSite=strict", "Path=/", "Max-Age=604800"):
            assert part in cookie
        assert (await http.get("/api/chat/threads")).status_code == 200
        clock.advance(timedelta(days=7).total_seconds())
        response = await http.get("/api/chat/threads")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


async def test_without_a_session_every_route_is_a_401(app) -> None:
    body = {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": "hi"}
    async with client(app) as http:
        for method, path, json_body in (
            ("POST", "/api/chat/logout", None),
            ("GET", "/api/chat/threads", None),
            ("GET", "/api/chat/threads/T1/messages", None),
            ("POST", "/api/chat/threads/T1/messages", body),
            ("POST", "/api/chat/threads/T1/read", {"up_to_message_id": "M1"}),
            ("GET", "/api/chat/stream", None),
        ):
            response = await http.request(method, path, json=json_body)
            assert response.status_code == 401, path


async def test_another_customers_thread_is_a_404_everywhere(app, store) -> None:
    store.owners["B-thread"] = Crypto(KEY).lookup_hash("919000000002")
    body = {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": "hi"}
    async with client(app) as http:
        await sign_in(http, "9000000001")
        assert (await http.get("/api/chat/threads")).json() == []
        for response in (
            await http.get("/api/chat/threads/B-thread/messages"),
            await http.post("/api/chat/threads/B-thread/messages", json=body),
            await http.post("/api/chat/threads/B-thread/read", json={"up_to_message_id": "M1"}),
            await http.get("/api/chat/threads/nothing/messages"),
        ):
            assert response.status_code == 404
            assert response.json()["error"]["code"] == "THREAD_NOT_FOUND"
    assert not store.accepted and not store.read


async def test_send_read_and_logout(app, store) -> None:
    store.owners["T1"] = Crypto(KEY).lookup_hash("919000000001")
    body = {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": "parso subah"}
    async with client(app) as http:
        await sign_in(http, "9000000001")
        sent = await http.post("/api/chat/threads/T1/messages", json=body)
        assert (sent.status_code, sent.json()) == (202, {"message_id": "M1"})
        [message] = store.accepted
        assert (message.channel, message.conversation_id, message.text) == ("webchat", "T1", "parso subah")
        read = await http.post("/api/chat/threads/T1/read", json={"up_to_message_id": "M1"})
        assert read.status_code == 204 and store.read == [("T1", "M1")]
        assert (await http.post("/api/chat/logout")).status_code == 204
        assert (await http.get("/api/chat/threads")).status_code == 401


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"client_message_id": "not-a-uuid", "text": "secret words"},
        {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": ""},
        {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": "   "},
        {"client_message_id": "11111111-1111-4111-8111-111111111111", "text": "x" * 2001},
    ],
)
async def test_a_bad_message_is_a_400_that_echoes_nothing(app, store, body) -> None:
    store.owners["T1"] = Crypto(KEY).lookup_hash("919000000001")
    async with client(app) as http:
        await sign_in(http, "9000000001")
        response = await http.post("/api/chat/threads/T1/messages", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"
    assert "secret words" not in response.text and not store.accepted


# ---------------------------------------------------------------------------------------- SSE streams


async def take(stream: EventStream, key, last_id, count: int) -> list[str]:
    """The first ``count`` frames after the opening comment."""
    first, sub = stream.subscribe(key, last_id)
    frames = stream.frames(first, sub)
    assert await anext(frames) == ":ok\n\n"
    got = [await anext(frames) for _ in range(count)]
    await frames.aclose()
    assert stream.client_count == 0
    return got


def data_of(frame: str) -> str:
    return next(line[6:] for line in frame.splitlines() if line.startswith("data: "))


async def test_a_new_client_gets_an_id_then_only_its_own_events() -> None:
    stream = EventStream()
    first, sub = stream.subscribe("a", None)
    frames = stream.frames(first, sub)
    await anext(frames)
    assert (await anext(frames)) == f"id: {stream.last_id}\n\n"
    stream.publish("for-b", "b")
    stream.publish("for-a", "a")
    assert data_of(await anext(frames)) == "for-a"
    await frames.aclose()


async def test_reconnecting_replays_the_gap_for_that_key_only() -> None:
    stream = EventStream()
    seen = stream.last_id
    for data, key in (("1", "a"), ("2", "b"), ("3", "a")):
        stream.publish(data, key)
    assert [data_of(f) for f in await take(stream, "a", seen, 2)] == ["1", "3"]


@pytest.mark.parametrize("last_id", ["deadbeef-1", "rubbish", "", "BOOT-0", "BOOT-99", "BOOT-²"])
async def test_an_unknown_or_too_old_id_gives_resync(last_id) -> None:
    stream = EventStream(ring_size=2)
    boot = stream.last_id.split("-")[0]
    for n in range(5):
        stream.publish(str(n))
    [frame] = await take(stream, None, last_id.replace("BOOT", boot), 1)
    assert "event: resync" in frame and f"id: {stream.last_id}" in frame


async def test_a_full_queue_gives_resync_and_drops_the_client() -> None:
    stream = EventStream(queue_size=3)
    first, sub = stream.subscribe(None, None)
    for n in range(5):
        stream.publish(str(n))
    assert stream.client_count == 0
    got = [frame async for frame in stream.frames(first, sub)]
    assert got[0] == ":ok\n\n" and "event: resync" in got[-1] and len(got) == 3


async def test_a_quiet_stream_sends_heartbeats_and_close_ends_it() -> None:
    stream = EventStream(heartbeat_s=0.01)
    first, sub = stream.subscribe(None, None)
    frames = stream.frames(first, sub)
    await anext(frames)
    await anext(frames)
    assert await anext(frames) == ":hb\n\n"
    stream.close()
    async with asyncio.timeout(1):
        assert [f async for f in frames] == []
    first, sub = stream.subscribe(None, None)  # after close: ends at once
    assert [f async for f in stream.frames(first, sub)][-1].startswith("id: ")


async def test_reset_changes_the_boot_id_so_old_ids_resync() -> None:
    stream = EventStream()
    stream.publish("x")
    old = stream.last_id
    stream.reset()
    [frame] = await take(stream, None, old, 1)
    assert "event: resync" in frame


def test_chat_events_are_keyed_and_lose_the_contact_key() -> None:
    hubs = SseHubs(FakeDb())
    _, mine = hubs.chat.subscribe("abc", None)
    payload = {"contact_key": "abc", "conversation_id": "C1", "message_id": "M1"}
    hubs._on_chat(None, 0, "chat_events", json.dumps(payload))
    hubs._on_chat(None, 0, "chat_events", "not json")
    frame = mine.queue.get_nowait()
    assert json.loads(data_of(frame)) == {"conversation_id": "C1", "message_id": "M1"}
    assert mine.queue.empty()


async def test_the_ops_stream_and_metrics_use_the_given_guard(clock) -> None:
    class Forbidden(AppError):
        code = "UNAUTHENTICATED"
        http_status = 401

    async def require_ops(request: Request):
        raise Forbidden("no")

    app = FastAPI()
    add_error_handlers(app)
    app.include_router(stream_router(SseHubs(FakeDb()), require_ops))
    app.include_router(metrics_router(FakeDb(), clock, require_ops))
    async with client(app) as http:
        for path in ("/api/stream", "/api/metrics?from=2026-12-01&to=2026-12-02"):
            assert (await http.get(path)).status_code == 401


# ---------------------------------------------------------------------------------------- metrics


def test_moments_are_india_time_unless_they_say_otherwise() -> None:
    assert parse_moment("2026-12-24") == datetime(2026, 12, 24, tzinfo=IST)
    assert parse_moment("2026-12-24T10:00:00") == datetime(2026, 12, 24, 10, tzinfo=IST)
    assert parse_moment("2026-12-24T10:00:00+00:00").utcoffset() == timedelta(0)
    for bad in (None, "", "yesterday", "2026-13-01"):
        with pytest.raises(BadRange):
            parse_moment(bad)


async def test_a_bad_range_is_a_400(clock) -> None:
    async def require_ops(request: Request):
        return None

    app = FastAPI()
    add_error_handlers(app)
    app.include_router(metrics_router(FakeDb(), clock, require_ops))
    async with client(app) as http:
        for query in ("", "?from=2026-12-02&to=2026-12-01", "?from=x&to=y"):
            response = await http.get(f"/api/metrics{query}")
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "BAD_RANGE"


def test_an_off_topic_close_is_a_resolved_outcome() -> None:  # SD-62
    assert "off_topic_closed" in RESOLVED and "off_topic_closed" not in RESCUED
    assert _by_outcome([])["off_topic_closed"] == 0
    assert set(_by_outcome([])) == {outcome.value for outcome in Outcome}


def test_handed_over_is_split_by_reason() -> None:
    rows = [("rto", None, 2), ("handed_over", "no_reply", 3), ("handed_over", "tries_exhausted", 1)]
    result = _by_outcome(rows)
    assert result["rto"] == 2 and result["opted_out"] == 0
    assert result["handed_over"] == {"no_reply": 3, "tries_exhausted": 1}


def test_cost_is_a_usd_range_and_null_while_a_call_is_unpriced() -> None:
    row = {
        "total_low": Decimal("0.3"), "total_high": Decimal("0.6"),
        "rescued_low": Decimal("0.1"), "rescued_high": Decimal("0.2"), "unpriced": 0,
    }  # fmt: skip
    assert _cost(row, 4, 6) == {
        "currency": "USD",
        "total": {"low": 0.3, "high": 0.6},
        "rescued_cost": {"low": 0.1, "high": 0.2},
        "non_rescued_cost": {"low": 0.2, "high": 0.4},
        "avg_cost_per_attempt": {"low": 0.075, "high": 0.15},
        "effective_cost_per_rescue": {"low": 0.05, "high": 0.1},
        "target_per_rescue": 0.111,
        "target_met": True,
    }
    # the upper limit decides: 0.6 over 5 rescues is 0.12
    assert _cost(row, 8, 5)["target_met"] is False
    unknown = _cost(row | {"unpriced": 1}, 4, 2)
    assert unknown["total"] is None and unknown["target_met"] is None
    assert _cost(row, 0, 0)["avg_cost_per_attempt"] is None
    assert _cost(row, 4, 0)["effective_cost_per_rescue"] is None
