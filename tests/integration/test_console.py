"""The ops console over HTTP on PostgreSQL, with the engine, the gate and the fake TMS behind it."""
# ruff: noqa: F401, F811  (fixtures are imported by name)

import httpx
import pytest
from fastapi import FastAPI

from app.api.auth import OpsAuth, auth_router, hash_password
from app.api.brands import brands_router
from app.api.console import console_router
from app.api.errors import add_error_handlers
from app.channels.registry import build_registry
from app.core.enums import State, WriteStatus
from app.db.repos.access import UserRepo
from app.domain.brands import BrandService
from app.outbound.gate import OutboundGate
from app.recorder.recorder import Recorder

from .test_conversation import CRYPTO, OWN, World, world
from .virtual_time import clock, db

ORIGIN = {"origin": "https://test"}
PASSWORD = "demo-only-test-password"


@pytest.fixture
async def users(db) -> dict[str, int]:
    hashed = hash_password(PASSWORD)
    async with db.tx() as tx:
        return {
            name: await UserRepo().upsert(tx, name, hashed, role)
            for name, role in (("desk1", "desk"), ("desk2", "desk"), ("lead", "ops_lead"))
        }


@pytest.fixture
async def console(world: World, users):
    """A client factory: ``await console("desk1")`` is signed in as that user."""
    db, clock, settings = world.db, world.clock, world.turns._settings
    recorder = Recorder()
    gate = OutboundGate(db, build_registry(settings, recorder), recorder, world.queue, clock)
    auth = OpsAuth(db, clock)
    app = FastAPI()
    add_error_handlers(app)
    app.include_router(auth_router(auth))
    app.include_router(
        console_router(
            db=db,
            clock=clock,
            crypto=CRYPTO,
            recorder=recorder,
            turns=world.turns,
            gate=gate,
            auth=auth,
        )
    )
    app.include_router(brands_router(db=db, brands=BrandService(db, recorder, clock), auth=auth))
    clients: list[httpx.AsyncClient] = []

    async def sign_in(username: str | None) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test", headers=ORIGIN
        )
        clients.append(client)
        if username:
            response = await client.post(
                "/api/auth/login", json={"username": username, "password": PASSWORD}
            )
            assert response.status_code == 204, response.text
        return client

    yield sign_in
    for client in clients:
        await client.aclose()


def code(response: httpx.Response) -> str:
    return response.json()["error"]["code"]


async def take_over(client: httpx.AsyncClient, cid: str) -> httpx.Response:
    version = (await client.get(f"/api/conversations/{cid}")).json()["version"]
    return await client.post(f"/api/conversations/{cid}/takeover", headers={"if-match": str(version)})


async def test_login_session_logout_and_expiry(world, console) -> None:
    anonymous = await console(None)
    assert code(await anonymous.get("/api/conversations")) == "UNAUTHENTICATED"
    bad = await anonymous.post("/api/auth/login", json={"username": "desk1", "password": "wrong"})
    assert (bad.status_code, code(bad)) == (401, "BAD_CREDENTIALS")

    desk = await console("desk1")
    cookie = desk.cookies["ndr_session"]
    assert (await desk.get("/api/auth/me")).json()["role"] == "desk"
    async with world.db.tx() as tx:  # only the hash of the token is stored
        stored = await tx.fetchval("SELECT token_hash FROM ops_session LIMIT 1")
    assert cookie.encode() != bytes(stored)

    assert (await desk.post("/api/auth/logout")).status_code == 204
    desk.cookies.set("ndr_session", cookie)
    assert (await desk.get("/api/auth/me")).status_code == 401  # a logged-out token is dead

    again = await console("desk1")
    await world.clock.sleep(12 * 3600 + 1)
    assert (await again.get("/api/auth/me")).status_code == 401


async def test_list_detail_cursor_and_timeline(world, console) -> None:
    first = await world.webchat("AWB1")
    item = world.ndr("AWB2", key=OWN)
    async with world.db.tx() as tx:  # a second conversation on the same contact
        await tx.execute(
            "INSERT INTO shipment (tenant_ref, awb) SELECT tenant_ref, 'AWB2' FROM ndr_event LIMIT 1"
        )
        await tx.execute(
            "INSERT INTO ndr_event (tenant_ref, ndr_id, ndr_seq, awb, brand, reason_code, attempt_no, "
            "attempted_at, payment_mode, contact_id, address_enc, items, first_contact_deadline, is_new, "
            "tms_status) SELECT tenant_ref, $1, 2, 'AWB2', brand, reason_code, attempt_no, attempted_at, "
            "payment_mode, contact_id, address_enc, items, first_contact_deadline, false, 'open' "
            "FROM ndr_event LIMIT 1",
            item["ndr_id"],
        )
        await tx.execute(
            "INSERT INTO conversation (id, tenant_ref, ndr_id, channel, flow, state) "
            "SELECT '01TESTSECOND', tenant_ref, $1, 'webchat', 'reschedule', 'NEW' FROM ndr_event LIMIT 1",
            item["ndr_id"],
        )
    desk = await console("desk1")

    page = (await desk.get("/api/conversations", params={"limit": 1})).json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    rest = (await desk.get("/api/conversations", params={"limit": 1, "cursor": page["next_cursor"]})).json()
    assert {page["items"][0]["id"], rest["items"][0]["id"]} == {first, "01TESTSECOND"}
    assert rest["next_cursor"] is None
    assert code(await desk.get("/api/conversations", params={"cursor": "nonsense"})) == "BAD_CURSOR"

    for params, expected in (
        ({"q": "AWB1"}, [first]),
        ({"state": "OPENED"}, [first]),
        ({"is_new": "false"}, ["01TESTSECOND"]),
        ({"brand": "Nobody"}, []),
    ):
        items = (await desk.get("/api/conversations", params=params)).json()["items"]
        assert [i["id"] for i in items] == expected, params

    detail = (await desk.get(f"/api/conversations/{first}")).json()
    assert detail["customer"]["phone"] == "919000000001" and detail["customer"]["name"] == "Demo"
    assert detail["ndr"]["address"]["pincode"] == "411021"
    assert [m["kind"] for m in detail["messages"]] == ["opener"]
    assert detail["brand"] == "Plum" and detail["cost_usd"] is None
    assert (await desk.get("/api/conversations/nothing")).status_code == 404

    events = (await desk.get("/api/shipments/AWB1/timeline", params={"limit": 1})).json()
    assert events["next_cursor"] == str(events["items"][0]["id"])
    after = await desk.get("/api/shipments/AWB1/timeline", params={"cursor": events["next_cursor"]})
    assert "MESSAGE_OUT" in [e["type"] for e in events["items"] + after.json()["items"]]
    assert (await desk.get("/api/shipments/NOPE/timeline")).status_code == 404
    assert (await desk.get("/api/alerts")).json() == []


async def test_an_unfamiliar_reason_is_shown_raw_and_as_understood(world, console) -> None:  # SD-58
    cid = await world.webchat("AWB1")
    desk = await console("desk1")
    [known] = (await desk.get("/api/conversations")).json()["items"]
    assert (known["reason_code"], known["understood_reason"]) == ("CUSTOMER_NOT_REACHABLE", None)

    raw, remark = "<b>??</b> " + "zz" * 2000, "Phone switched off, no answer at door"
    for reading in ("CUSTOMER_NOT_REACHABLE", "NOT_FIXABLE", "UNKNOWN"):
        async with world.db.tx() as tx:
            await tx.execute("UPDATE ndr_event SET reason_code = $1, courier_remark = $2", raw, remark)
            await tx.execute("UPDATE conversation SET understood_reason = $1", reading)
        [summary] = (await desk.get("/api/conversations")).json()["items"]
        detail = (await desk.get(f"/api/conversations/{cid}")).json()
        for view in (summary, detail):
            assert (view["reason_code"], view["understood_reason"]) == (raw, reading)
        assert detail["ndr"]["courier_remark"] == remark


async def test_conversations_are_filtered_by_the_off_topic_outcome(world, console) -> None:
    cid = await world.webchat("AWB1")
    desk = await console("desk1")
    where = {"outcome": "off_topic_closed"}
    assert (await desk.get("/api/conversations", params=where)).json()["items"] == []
    async with world.db.tx() as tx:
        await tx.execute("UPDATE conversation SET state = 'CLOSED', outcome = 'off_topic_closed'")
    [found] = (await desk.get("/api/conversations", params=where)).json()["items"]
    assert (found["id"], found["outcome"]) == (cid, "off_topic_closed")


async def test_takeover_blocks_the_agent_and_the_desk_replies(world, console, users) -> None:
    cid = await world.webchat("AWB1")
    desk, other, lead = await console("desk1"), await console("desk2"), await console("lead")

    assert code(await desk.post(f"/api/conversations/{cid}/messages", json={"text": "hi"})) == (
        "NOT_ASSIGNED"
    )
    missing = await desk.post(f"/api/conversations/{cid}/takeover")
    assert (missing.status_code, code(missing)) == (428, "IF_MATCH_REQUIRED")
    stale = await desk.post(f"/api/conversations/{cid}/takeover", headers={"if-match": "999"})
    assert code(stale) == "VERSION_CONFLICT"

    taken = await take_over(desk, cid)
    assert taken.status_code == 200 and taken.json()["assigned_to"] == users["desk1"]
    assert code(await take_over(other, cid)) == "TAKEN_BY_OTHER"
    assert code(await other.post(f"/api/conversations/{cid}/handback")) == "NOT_ASSIGNED"

    # the agent's next turn says nothing
    before = len(await world.messages(cid))
    message_id = await world.chat(cid, "day after tomorrow morning")
    await world.drain()
    assert len(await world.messages(cid)) == before + 1, message_id

    blocked = await desk.post(f"/api/conversations/{cid}/messages", json={"text": "I can give 10% off"})
    assert (blocked.status_code, code(blocked)) == (422, "GUARDRAIL_BLOCKED")
    assert blocked.json()["error"]["fields"]["term"]
    sent = await desk.post(f"/api/conversations/{cid}/messages", json={"text": "We will call you today."})
    assert sent.status_code == 201, sent.text
    assert (sent.json()["author"], sent.json()["delivery"]) == ("human", "sent")

    assert (await lead.post(f"/api/conversations/{cid}/handback")).json()["mode"] == "agent"
    assert "TAKEOVER" in await world.events(cid) and "HANDBACK" in await world.events(cid)

    async with world.db.tx() as tx:
        await tx.execute("UPDATE customer_contact SET opted_out = true")
    assert (await take_over(desk, cid)).status_code == 200
    refused = await desk.post(f"/api/conversations/{cid}/messages", json={"text": "Hello again"})
    assert code(refused) == "OPTED_OUT"


async def test_desk_actions_and_resolving(world, console) -> None:
    cid = await world.webchat("AWB1")
    desk, other = await console("desk1"), await console("desk2")
    await take_over(desk, cid)
    url = f"/api/conversations/{cid}/actions"
    booking = {"action": "reattempt", "payload": {"date": "2026-12-26", "slot": "morning"}}

    assert code(await other.post(url, json=booking)) == "NOT_ASSIGNED"
    invalid = await desk.post(url, json={"action": "reattempt", "payload": {"date": "2020-01-01"}})
    assert (invalid.status_code, code(invalid)) == (422, "VALIDATION_FAILED")

    booked = await desk.post(url, json=booking)
    assert booked.status_code == 202, booked.text
    assert booked.json()["status"] == WriteStatus.CONFIRMED
    second = await desk.post(
        url, json={"action": "reattempt", "payload": {"date": "2026-12-26", "slot": "evening"}}
    )
    assert (second.status_code, code(second)) == (409, "LEDGER_REFUSED")
    assert second.json()["error"]["fields"]["reason"] == "ALREADY_BOOKED"
    assert world.fake.applied["AWB1", "reattempt"] == 1
    writes = (await desk.get(f"/api/conversations/{cid}")).json()["writes"]
    payload = writes[0]["payload"]
    assert (payload["date"], payload["slot"]) == ("2026-12-26", "morning")
    assert writes[0]["source"] == "human"

    resolved = await desk.post(
        f"/api/conversations/{cid}/ops-resolved", json={"note": "Spoke to Demo on 9000000001"}
    )
    assert resolved.status_code == 200
    async with world.db.tx() as tx:
        note = await tx.fetchval("SELECT details->>'note' FROM timeline_event WHERE type = 'OPS_RESOLVED'")
    assert note and "9000000001" not in note and "Demo" not in note
    assert (await world.conversation(cid)).state is State.CLOSED
    assert (await desk.post("/api/conversations/nothing/ops-resolved", json={"note": "x"})).status_code == 404


async def test_brands_and_origin(world, console) -> None:
    desk, lead = await console("desk1"), await console("lead")
    brands = (await desk.get("/api/brands")).json()
    assert {"_default", "Plum"} <= {b["brand"] for b in brands}

    assert code(await desk.put("/api/brands/Plum", json={"tone": "warm"})) == "FORBIDDEN"
    updated = await lead.put("/api/brands/Plum", json={"tone": "warm"})
    assert updated.status_code == 200
    assert (updated.json()["tone"], updated.json()["updated_by"]) == ("warm", "lead")
    assert code(await lead.put("/api/brands/Plum", json={"tone": "rude"})) == "VALIDATION_FAILED"

    foreign = await lead.put(
        "/api/brands/Plum", json={"tone": "formal"}, headers={"origin": "https://evil.example"}
    )
    assert (foreign.status_code, code(foreign)) == (403, "BAD_ORIGIN")
