"""The web chat from ingestion to a confirmed booking, with every LLD 10 endpoint over real HTTP.

The app is wired by app.web.build and the worker by app.worker.build, on real time.
"""

import asyncio
import contextlib
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app import web as web_process
from app import worker as worker_process
from app.api.auth import hash_password
from app.config import Settings
from app.core.clock import IST, SystemClock
from app.db.pool import Database
from app.db.repos.access import UserRepo
from app.domain.brands import seed_brands
from app.tms.client import make_http_client

from .fake_tms import FakeTms
from .test_chat_api import Reader, open_stream, serving
from .test_conversation import KEY, OWN, ScriptedProvider, bookable_day

PHONE, NAME, LINE1 = "9123456780", "Canary Person", "77 Canary Lane"
PASSWORD = "demo-only-test-password"


@pytest.fixture
async def stack(db: Database):
    clock = SystemClock()
    fake = FakeTms(clock)
    await fake.start()
    tenant = fake.add_tenant(OWN, shipments=0)
    tenant.add("AWB1", clock.now().isoformat(), name=NAME, phone=PHONE)
    tenant.ndrs["AWB1"]["address"]["line1"] = LINE1
    await seed_brands(db)
    async with db.tx() as tx:
        for name, role in (("desk1", "desk"), ("lead", "ops_lead")):
            await UserRepo().upsert(tx, name, hash_password(PASSWORD), role)
    settings = Settings(
        tms_api_key=SecretStr(OWN),
        tms_base_url=fake.url,
        pii_encryption_key=SecretStr(KEY),
        eval_hooks_enabled=False,
        _env_file=None,
    )
    async with make_http_client(fake.url) as tms_http:
        web = web_process.build(settings, db, tms_http, clock, ScriptedProvider())
        worker = worker_process.build(settings, db, tms_http, clock, ScriptedProvider())
        async with serving(SimpleNamespace(hubs=web.hubs, app=web.app)) as (_, _, base):
            yield SimpleNamespace(db=db, fake=fake, tenant=tenant, worker=worker, base=base, clock=clock)
    await fake.stop()


@contextlib.asynccontextmanager
async def working(stack):
    stop = asyncio.Event()
    task = asyncio.create_task(worker_process.run(stack.worker, stack.db, stop))
    try:
        yield
    finally:
        stop.set()
        async with asyncio.timeout(15):
            await task


def ok(response: httpx.Response, status: int = 200):
    assert response.status_code == status, f"{response.request.url}: {response.status_code} {response.text}"
    return response.json() if response.content else None


async def next_message(stream: Reader, seen: list, http: httpx.AsyncClient, thread: str) -> dict:
    """Wait for a live event, then fetch what it announced, as the browser does."""
    event = await stream.next_event(10)
    seen.append(event)
    message_id = json.loads(event["data"])["message_id"]
    page = ok(await http.get(f"/api/chat/threads/{thread}/messages"))
    [message] = [m for m in page["items"] if m["id"] == message_id]
    return message


async def ops_client(base: str, username: str) -> httpx.AsyncClient:
    http = httpx.AsyncClient(base_url=base, headers={"origin": base}, timeout=30)
    login = await http.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    ok(login, 204)
    # the cookie is Secure and this server is plain HTTP, so it is sent by hand
    http.headers["cookie"] = f"ndr_session={login.cookies['ndr_session']}"
    return http


async def test_from_opener_to_booking_with_live_updates_and_every_endpoint(stack) -> None:
    base, events = stack.base, []
    async with httpx.AsyncClient(base_url=base, timeout=30) as chat:
        login = await chat.post("/api/chat/login", json={"phone": PHONE})
        ok(login, 204)
        cookie = f"ndr_chat={login.cookies['ndr_chat']}"
        chat.headers["cookie"] = cookie
        desk = await ops_client(base, "desk1")
        lead = await ops_client(base, "lead")
        ops_cookie = desk.headers["cookie"]
        try:
            assert ok(await chat.get("/api/chat/threads")) == []
            async with (
                open_stream(base, "/api/chat/stream", cookie=cookie) as live,
                open_stream(base, "/api/stream", cookie=ops_cookie) as ops_live,
            ):
                await live.ready()
                await ops_live.ready()
                async with working(stack):
                    # the NDR is ingested and the opener appears
                    event = await live.next_event(15)
                    events.append(event)
                    thread = json.loads(event["data"])["conversation_id"]
                    [listed] = ok(await chat.get("/api/chat/threads"))
                    assert (listed["id"], listed["unread"]) == (thread, 1)
                    [opener] = ok(await chat.get(f"/api/chat/threads/{thread}/messages"))["items"]
                    assert opener["id"] == json.loads(event["data"])["message_id"]
                    detail = ok(await desk.get(f"/api/conversations/{thread}"))
                    assert detail["first_contact_at"] is not None  # fetching it was first contact

                    url = f"/api/chat/threads/{thread}/messages"
                    say = {"client_message_id": str(uuid4()), "text": f"{bookable_day(2)} morning"}
                    ok(await chat.post(url, json=say), 202)
                    confirm_back = await next_message(live, events, chat, thread)
                    assert not confirm_back["mine"]
                    assert stack.fake.applied["AWB1", "reattempt"] == 0

                    ok(await chat.post(url, json={"client_message_id": str(uuid4()), "text": "haan"}), 202)
                    confirmed = await next_message(live, events, chat, thread)
                    assert not confirmed["mine"] and confirmed["id"] != confirm_back["id"]

                ops_events = []
                with contextlib.suppress(TimeoutError):
                    while True:
                        ops_events.append(await ops_live.next_event(0.5))
                assert any(json.loads(e["data"])["type"] == "message.created" for e in ops_events)
                events.extend(ops_events)

            assert stack.fake.applied["AWB1", "reattempt"] == 1
            assert stack.tenant.shipments["AWB1"]["next_attempt"]["slot"] == "morning"
            detail = ok(await desk.get(f"/api/conversations/{thread}"))
            assert detail["outcome"] == "rescued_reattempt"
            assert [w["status"] for w in detail["writes"]] == ["confirmed"]

            seen_types = set()
            with contextlib.suppress(TimeoutError, EOFError):
                stale = {"cookie": ops_cookie, "last-event-id": "x-0"}
                async with open_stream(base, "/api/stream", **stale) as s:
                    events.append(await s.next_event())  # an unknown id is told to reload
                    assert events[-1]["event"] == "resync"
            for event in events:
                seen_types.add(event.get("event", "message"))
                for canary in (PHONE, NAME, LINE1, f"{bookable_day(2)} morning", confirm_back["text"]):
                    assert canary not in str(event)
            assert seen_types == {"message", "resync"}

            read = {"up_to_message_id": confirmed["id"]}
            ok(await chat.post(f"/api/chat/threads/{thread}/read", json=read), 204)
            assert ok(await chat.get("/api/chat/threads"))[0]["unread"] == 0

            # the rest of the console
            assert ok(await desk.get("/api/auth/me"))["username"] == "desk1"
            assert [c["id"] for c in ok(await desk.get("/api/conversations"))["items"]] == [thread]
            assert ok(await desk.get("/api/shipments/AWB1/timeline"))["items"]
            assert isinstance(ok(await desk.get("/api/alerts")), list)
            today = stack.clock.now().astimezone(IST).date()
            span = {"from": today.replace(day=1).isoformat(), "to": "9000-01-01"}
            figures = ok(await desk.get("/api/metrics", params=span))
            assert (figures["attempted"], figures["contacted"], figures["rescued"]) == (1, 1, 1)
            assert ok(await desk.get("/api/brands"))
            ok(await lead.put("/api/brands/Plum", json={"tone": "warm"}))

            version = ok(await desk.get(f"/api/conversations/{thread}"))["version"]
            here = f"/api/conversations/{thread}"
            ok(await desk.post(f"{here}/takeover", headers={"if-match": str(version)}))
            ok(await desk.post(f"{here}/messages", json={"text": "We will call you."}), 201)
            booking = {"action": "reattempt", "payload": dict(stack.tenant.shipments["AWB1"]["next_attempt"])}
            url = f"/api/conversations/{thread}/actions"
            same = ok(await desk.post(url, json=booking), 202)  # the booking already made, not a new one
            assert same["write_id"] == detail["writes"][0]["id"]
            booking["payload"]["slot"] = "evening"
            second = await desk.post(url, json=booking)
            assert second.status_code == 409, second.text
            assert second.json()["error"]["code"] == "LEDGER_REFUSED"
            assert stack.fake.applied["AWB1", "reattempt"] == 1
            ok(await desk.post(f"/api/conversations/{thread}/handback"))
            ok(await desk.post(f"/api/conversations/{thread}/ops-resolved", json={"note": "done"}))

            # bad characters and dates are refused, not crashes
            for bad in (
                await desk.get("/api/conversations", params={"q": "a\x00b"}),
                await desk.get("/api/conversations/a%00b"),
                await desk.get("/api/shipments/a%00b/timeline"),
                await desk.get("/api/metrics", params=span | {"brand": "a\x00"}),
                await desk.get("/api/metrics", params={"from": "0001-01-01", "to": "2026-01-01"}),
                await chat.get(f"/api/chat/threads/{thread}/messages", params={"after": "\x00"}),
                await chat.post(f"/api/chat/threads/{thread}/read", json={"up_to_message_id": "\x00"}),
                await chat.post(
                    "/api/auth/login", json={"username": "a\x00", "password": "x"}, headers={"origin": base}
                ),
            ):
                assert bad.status_code == 400, f"{bad.request.url}: {bad.status_code} {bad.text}"

            ok(await chat.post("/api/tms/webhook", json={}), 202)
            ok(await chat.get("/healthz"))
            assert (await chat.get("/readyz")).status_code in (200, 503)
            assert (await chat.post("/api/eval/conversations", json={})).status_code == 404
            ok(await desk.post("/api/auth/logout"), 204)
            assert (await desk.get("/api/auth/me")).status_code == 401
            ok(await chat.post("/api/chat/logout"), 204)
            assert (await chat.get("/api/chat/threads")).status_code == 401
        finally:
            await desk.aclose()
            await lead.aclose()
