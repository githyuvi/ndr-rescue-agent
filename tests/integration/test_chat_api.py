"""The chat API, the SSE hubs and the metrics on PostgreSQL; live streams over a real uvicorn server."""

import asyncio
import json
import signal
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from pydantic import SecretStr

from app.api.chat import CHAT_COOKIE, chat_router
from app.api.errors import add_error_handlers
from app.api.metrics import metrics_router
from app.api.sse import SseHubs, close_on_exit, stream_router
from app.channels.inbound import InboundRouter
from app.channels.registry import build_registry
from app.config import Settings
from app.core.clock import IST, SystemClock
from app.core.crypto import Crypto
from app.core.enums import ChannelName, Flow
from app.core.ids import new_ulid, tenant_ref_for
from app.core.records import NewConversation, NewNdr, NewOutbound, Sealed
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.jobs.queue import JobQueue
from app.outbound.gate import OutboundGate
from app.recorder.events import ConversationUpdated
from app.recorder.recorder import Recorder

OWN = SecretStr("fake-own-key-for-tests")
KEY = SecretStr("A" * 43 + "=")
CRYPTO = Crypto(KEY)
TENANT = tenant_ref_for(OWN)
CANARY_PHONE = "9123456780"


async def allow_ops(request: Request):
    return "ops"


class World:
    def __init__(self, db) -> None:
        self.db = db
        self.settings = Settings(tms_api_key=OWN, pii_encryption_key=KEY, _env_file=None)
        self.clock = SystemClock()
        self.recorder = Recorder()
        queue = JobQueue(db, self.recorder)
        registry = build_registry(self.settings, self.recorder)
        self.gate = OutboundGate(db, registry, self.recorder, queue, self.clock)
        self.inbound = InboundRouter(db, self.recorder, queue, self.clock, ContactRepo(CRYPTO))
        self.hubs = SseHubs(db)
        self.app = FastAPI()
        add_error_handlers(self.app)
        self.app.include_router(
            chat_router(db, self.settings, CRYPTO, self.clock, self.inbound, self.hubs)
        )
        self.app.include_router(stream_router(self.hubs, allow_ops))
        self.app.include_router(metrics_router(db, self.clock, allow_ops))

    async def conversation(
        self,
        phone: str,
        *,
        brand: str = "Plum",
        channel: str = "webchat",
        tenant: str = TENANT,
        is_new: bool = True,
        attempted_at: datetime | None = None,
    ) -> str:
        key = new_ulid()
        awb, ndr_id = f"AWB{key}", f"NDR{key}"
        at = attempted_at or self.clock.now()
        async with self.db.tx() as tx:
            contact = await ContactRepo(CRYPTO).upsert(tx, tenant, phone, "Demo Person", None)
            await ShipmentRepo().ensure(tx, tenant, awb)
            await NdrRepo().upsert(
                tx,
                NewNdr(
                    tenant_ref=tenant,
                    ndr_id=ndr_id,
                    awb=awb,
                    brand=brand,
                    reason_code="CUSTOMER_NOT_REACHABLE",
                    attempt_no=1,
                    attempted_at=at,
                    payment_mode="COD",
                    contact_id=contact.id,
                    address=Sealed(blob=CRYPTO.seal("{}")),
                    items=[{"sku": "S", "name": "Kurta", "qty": 1}],
                    first_contact_deadline=at,
                    is_new=is_new,
                ),
            )
            row = await ConversationRepo().insert(
                tx,
                NewConversation(
                    id=new_ulid(),
                    tenant_ref=tenant,
                    ndr_id=ndr_id,
                    channel=ChannelName(channel),
                    flow=Flow.RESCHEDULE,
                ),
            )
        return row.id

    async def post(self, conversation_id: str, text: str, kind: str = "opener", author: str = "agent") -> str:
        """An agent message, sent through the real gate."""
        async with self.db.tx() as tx:
            message = await MessageRepo().insert_outbound(
                tx,
                NewOutbound(
                    id=new_ulid(),
                    conversation_id=conversation_id,
                    channel=ChannelName("webchat"),
                    author=author,  # type: ignore[arg-type]
                    kind=kind,
                    text=text,
                ),
            )
        await self.gate.send(message.id)
        return message.id

    def client(self) -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=self.app)
        return httpx.AsyncClient(transport=transport, base_url="https://test")


@pytest.fixture
async def world(db):
    return World(db)


async def sign_in(http: httpx.AsyncClient, phone: str) -> str:
    response = await http.post("/api/chat/login", json={"phone": phone})
    assert response.status_code == 204, response.text
    return http.cookies[CHAT_COOKIE]


# ------------------------------------------------------------------------------------------- chat


async def test_the_thread_from_opener_to_reply_and_read(world) -> None:
    cid = await world.conversation("9000000001")
    async with world.client() as http:
        await sign_in(http, "+91 90000 00001")
        [before] = (await http.get("/api/chat/threads")).json()
        assert (before["id"], before["last_text"], before["unread"], before["open"]) == (cid, None, 0, True)

        opener = await world.post(cid, "Hello from Plum")
        [thread] = (await http.get("/api/chat/threads")).json()
        assert (thread["brand"], thread["item"]) == ("Plum", "Kurta")
        assert (thread["last_text"], thread["unread"]) == ("Hello from Plum", 1)

        page = (await http.get(f"/api/chat/threads/{cid}/messages")).json()
        assert [(m["id"], m["mine"], m["text"]) for m in page["items"]] == [
            (opener, False, "Hello from Plum")
        ]
        assert page["next_cursor"] is None
        async with world.db.tx() as tx:
            conversation = await ConversationRepo().get(tx, cid)
            delivered = await MessageRepo().get(tx, opener)
        assert conversation.first_contact_at is not None and delivered.delivery == "delivered"

        body = {"client_message_id": str(uuid4()), "text": "parso subah"}
        first = await http.post(f"/api/chat/threads/{cid}/messages", json=body)
        second = await http.post(f"/api/chat/threads/{cid}/messages", json=body)
        assert first.status_code == second.status_code == 202
        assert first.json() == second.json()  # a double submit is one message

        after = (await http.get(f"/api/chat/threads/{cid}/messages", params={"after": opener})).json()
        assert [(m["mine"], m["text"]) for m in after["items"]] == [(True, "parso subah")]

        read = await http.post(f"/api/chat/threads/{cid}/read", json={"up_to_message_id": opener})
        assert read.status_code == 204
        [thread] = (await http.get("/api/chat/threads")).json()
        assert (thread["unread"], thread["last_text"]) == (0, "parso subah")


async def test_blocked_and_queued_messages_stay_hidden(world) -> None:
    cid = await world.conversation("9000000001")
    async with world.db.tx() as tx:
        await ConversationRepo().set_mode(
            tx, cid, expected_version=None, mode="human", assigned_to=None, allow_from_user=None
        )
    blocked = await world.post(cid, "agent text after takeover", "reply")
    async with world.client() as http:
        await sign_in(http, "9000000001")
        assert (await http.get(f"/api/chat/threads/{cid}/messages")).json()["items"] == []
        [thread] = (await http.get("/api/chat/threads")).json()
    assert thread["last_text"] is None
    async with world.db.tx() as tx:
        assert (await MessageRepo().get(tx, blocked)).delivery == "blocked"


async def test_a_conversation_handed_over_without_a_message_is_not_a_thread(world) -> None:
    """SD-60: a lost parcel goes to ops and nothing is said, so the customer has no empty chat. When the
    desk writes to them, the thread appears."""
    cid = await world.conversation("9000000001")

    async def threads() -> list[dict]:
        return (await http.get("/api/chat/threads")).json()

    async with world.client() as http:
        await sign_in(http, "9000000001")
        for state in ("HANDED_OVER", "CLOSED"):  # and still not after the desk has resolved it
            async with world.db.tx() as tx:
                await tx.execute("UPDATE conversation SET state = $2 WHERE id = $1", cid, state)
            assert await threads() == []
        await world.post(cid, "Your parcel was lost. We are sorry.", "human")
        assert [t["last_text"] for t in await threads()] == ["Your parcel was lost. We are sorry."]


async def test_a_customer_can_write_in_a_closed_thread(world) -> None:
    """A chat closed as off-topic opens again when the customer writes about the delivery (SD-62)."""
    cid = await world.conversation("9000000001")
    await world.post(cid, "I can only help with this delivery, so I am closing this chat now.")
    async with world.db.tx() as tx:
        await tx.execute(
            "UPDATE conversation SET state = 'CLOSED', outcome = 'off_topic_closed', opened_at = now() "
            "WHERE id = $1",
            cid,
        )
    async with world.client() as http:
        await sign_in(http, "9000000001")
        [thread] = (await http.get("/api/chat/threads")).json()
        assert (thread["id"], thread["open"]) == (cid, False)
        body = {"client_message_id": str(uuid4()), "text": "please deliver tomorrow"}
        sent = await http.post(f"/api/chat/threads/{cid}/messages", json=body)
        assert sent.status_code == 202
        items = (await http.get(f"/api/chat/threads/{cid}/messages")).json()["items"]
        assert [m["mine"] for m in items] == [False, True]
    async with world.db.tx() as tx:
        jobs = await tx.fetch("SELECT kind FROM job WHERE message_id = $1", sent.json()["message_id"])
    assert [j["kind"] for j in jobs] == ["process_inbound"]


async def test_a_closed_thread_taken_over_by_the_desk_is_open_and_labelled(world) -> None:
    """SD-82: the customer is not told "closed" while a desk user has the thread, and sees who wrote."""
    cid = await world.conversation("9000000001")
    await world.post(cid, "Your slot is booked.")
    async with world.db.tx() as tx:
        await tx.execute(
            "UPDATE conversation SET state = 'CLOSED', outcome = 'rescued_reattempt', opened_at = now() "
            "WHERE id = $1",
            cid,
        )
    async with world.client() as http:
        await sign_in(http, "9000000001")
        [thread] = (await http.get("/api/chat/threads")).json()
        assert (thread["open"], thread["mode"]) == (False, "agent")
        async with world.db.tx() as tx:
            await ConversationRepo().set_mode(
                tx, cid, expected_version=None, mode="human", assigned_to=None, allow_from_user=None
            )
        await world.post(cid, "This is the support team.", "human", "human")
        [thread] = (await http.get("/api/chat/threads")).json()
        assert (thread["open"], thread["mode"]) == (True, "human")
        items = (await http.get(f"/api/chat/threads/{cid}/messages")).json()["items"]
        assert [m["from_desk"] for m in items] == [False, True]


async def test_one_customer_cannot_reach_anothers_thread(world) -> None:
    mine = await world.conversation("9000000001")
    theirs = await world.conversation("9000000002")
    eval_thread = await world.conversation("9000000001", channel="eval", tenant="0badf00d")
    await world.post(theirs, "private")
    body = {"client_message_id": str(uuid4()), "text": "hi"}
    async with world.client() as http:
        await sign_in(http, "9000000001")
        assert [t["id"] for t in (await http.get("/api/chat/threads")).json()] == [mine]
        for cid in (theirs, eval_thread):
            for response in (
                await http.get(f"/api/chat/threads/{cid}/messages"),
                await http.post(f"/api/chat/threads/{cid}/messages", json=body),
                await http.post(f"/api/chat/threads/{cid}/read", json={"up_to_message_id": "x"}),
            ):
                assert response.status_code == 404
                assert response.json()["error"]["code"] == "THREAD_NOT_FOUND"
    async with world.db.tx() as tx:
        rows = await MessageRepo().list_for_conversation(tx, theirs)
    assert [(m.direction, m.delivery) for m in rows] == [("out", "sent")]


async def test_a_number_with_no_conversations_signs_in_and_sees_an_empty_list(world) -> None:
    async with world.client() as http:
        await sign_in(http, "9000000009")
        assert (await http.get("/api/chat/threads")).json() == []


# ------------------------------------------------------------------------------------------- live SSE


@asynccontextmanager
async def serving(world: World):
    async with world.hubs:
        server = uvicorn.Server(
            uvicorn.Config(world.app, host="127.0.0.1", port=0, log_config=None, access_log=False)
        )
        close_on_exit(server, world.hubs)
        task = asyncio.create_task(server.serve())
        async with asyncio.timeout(10):
            while not server.started:  # noqa: ASYNC110  (uvicorn has no event for this)
                await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        try:
            yield server, task, f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            world.hubs.close()
            async with asyncio.timeout(10):
                await task


class Reader:
    """One open stream. ``next_event`` skips comments and id-only blocks."""

    def __init__(self, response: httpx.Response) -> None:
        self._lines = response.aiter_lines()
        self.last_id: str | None = None

    async def next_block(self) -> dict[str, str]:
        block: dict[str, str] = {}
        async for line in self._lines:
            if not line:
                if block:
                    return block
                continue
            if not line.startswith(":"):
                name, _, value = line.partition(": ")
                block[name] = value
        raise EOFError

    async def next_event(self, wait_s: float = 2.0) -> dict[str, str]:
        async with asyncio.timeout(wait_s):
            while True:
                block = await self.next_block()
                self.last_id = block.get("id", self.last_id)
                if "data" in block:
                    return block

    async def ready(self) -> None:
        async with asyncio.timeout(2):
            self.last_id = (await self.next_block())["id"]


@asynccontextmanager
async def open_stream(base: str, path: str, **headers: str):
    async with httpx.AsyncClient(base_url=base, timeout=10) as http:
        async with http.stream("GET", path, headers=headers) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            yield Reader(response)


async def token_for(world: World, phone: str) -> str:
    async with world.client() as http:
        return f"{CHAT_COOKIE}={await sign_in(http, phone)}"


async def test_events_reach_ops_and_only_the_owning_customer(world) -> None:
    cid = await world.conversation(CANARY_PHONE)
    owner, other = await token_for(world, CANARY_PHONE), await token_for(world, "9000000002")
    async with serving(world) as (_, _, base):
        async with (
            open_stream(base, "/api/stream") as ops,
            open_stream(base, "/api/chat/stream", cookie=owner) as mine,
            open_stream(base, "/api/chat/stream", cookie=other) as theirs,
        ):
            for reader in (ops, mine, theirs):
                await reader.ready()
            message_id = await world.post(cid, "Hello CANARY-TEXT")
            event = await ops.next_event()
            assert json.loads(event["data"]) == {
                "type": "message.created",
                "conversation_id": cid,
                "message_id": message_id,
            }
            chat_event = await mine.next_event()
            assert json.loads(chat_event["data"]) == {"conversation_id": cid, "message_id": message_id}
            for block in (event, chat_event):
                for canary in (CANARY_PHONE, "CANARY-TEXT", "Demo Person"):
                    assert canary not in str(block)
            with pytest.raises(TimeoutError):
                await theirs.next_event(0.3)
        async with asyncio.timeout(5):  # a closed browser tab is forgotten
            while world.hubs.ops.client_count or world.hubs.chat.client_count:
                world.hubs.ops.publish("{}")
                await asyncio.sleep(0.05)


async def test_a_reconnect_replays_the_gap_and_a_lost_listener_gives_resync(world) -> None:
    async def emit(conversation_id: str) -> None:
        async with world.db.tx() as tx:
            await world.recorder.notify(tx, ConversationUpdated(conversation_id=conversation_id))

    async with serving(world) as (_, _, base):
        async with open_stream(base, "/api/stream") as ops:
            await ops.ready()
            await emit("C1")
            await ops.next_event()
        seen = ops.last_id
        await emit("C2")
        async with asyncio.timeout(2):
            while world.hubs.ops.last_id == seen:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        async with open_stream(base, "/api/stream", **{"last-event-id": seen}) as again:
            assert json.loads((await again.next_event())["data"])["conversation_id"] == "C2"

            pid = world.hubs.connection.get_server_pid()
            async with world.db.tx() as tx:
                await tx.execute("SELECT pg_terminate_backend($1)", pid)
            assert (await again.next_event(5))["event"] == "resync"
        async with asyncio.timeout(10):
            while world.hubs.connection is None or world.hubs.connection.get_server_pid() == pid:  # noqa
                await asyncio.sleep(0.05)
        async with open_stream(base, "/api/stream", **{"last-event-id": seen}) as late:
            assert (await late.next_event())["event"] == "resync"
            await emit("C3")
            assert json.loads((await late.next_event())["data"])["conversation_id"] == "C3"


async def test_an_open_stream_does_not_block_the_server_shutdown(world) -> None:
    async with serving(world) as (server, task, base):
        async with open_stream(base, "/api/stream") as ops:
            await ops.ready()
            server.handle_exit(signal.SIGTERM, None)
            server._captured_signals.clear()  # or uvicorn re-raises it in the test process
            async with asyncio.timeout(5):
                await task
                with pytest.raises(EOFError):
                    await ops.next_block()


# ------------------------------------------------------------------------------------------- metrics


DAY = datetime(2026, 12, 20, 10, 0, tzinfo=IST)


async def seed(
    world: World,
    *,
    opened: datetime | None = DAY,
    contact_after: int | None = None,
    resolved_after: int | None = None,
    outcome: str | None = None,
    reason: str | None = None,
    replied: bool = False,
    is_new: bool = True,
    brand: str = "Plum",
    channel: str = "webchat",
    costs: tuple[str | None, ...] = (),
) -> None:
    """Minutes: contact_after from the failed attempt, resolved_after from first contact."""
    cid = await world.conversation(
        "9000000001", brand=brand, channel=channel, is_new=is_new, attempted_at=DAY
    )
    contact = None if contact_after is None else DAY + timedelta(minutes=contact_after)
    resolved = None if resolved_after is None else contact + timedelta(minutes=resolved_after)
    state = "CLOSED" if outcome else "OPENED"
    async with world.db.tx() as tx:
        await tx.execute(
            "UPDATE conversation SET opened_at = $2, first_contact_at = $3, resolved_at = $4, "
            "outcome = $5, outcome_reason = $6, state = $7 WHERE id = $1",
            cid,
            opened,
            contact,
            resolved,
            outcome,
            reason,
            state,
        )
        if replied:
            for _ in range(2):  # counted once per conversation
                await tx.execute(
                    "INSERT INTO message (id, conversation_id, channel, direction, author, kind, text, "
                    "delivery) VALUES ($1,$2,$3,'in','customer','inbound','x','received')",
                    new_ulid(),
                    cid,
                    channel,
                )
        for cost in costs:
            await tx.execute(
                "INSERT INTO cost_record (conversation_id, component, units, cost_usd_low, cost_usd_high) "
                "VALUES ($1,'llm','{}',$2,$3)",
                cid,
                None if cost is None else Decimal(cost),
                None if cost is None else Decimal(cost) * 2,
            )


async def seed_set(world: World) -> None:
    rescued = "rescued_reattempt"
    await seed(world, contact_after=10, resolved_after=20, outcome=rescued, replied=True, costs=("1", "0.5"))
    await seed(world, contact_after=50, resolved_after=60, outcome="rto", replied=True, costs=("2",))
    await seed(
        world,
        contact_after=20,
        resolved_after=600,
        outcome="handed_over",
        reason="no_reply",
        costs=("0.5",),
    )
    await seed(world, contact_after=None)  # opened, never fetched
    await seed(world, contact_after=100, is_new=False)
    await seed(
        world,
        contact_after=40,
        resolved_after=100,
        outcome="rescued_prepaid",
        replied=True,
        channel="eval",
        brand="Other",
    )
    await seed(world, opened=None)  # never started: not attempted
    await seed(world, opened=DAY - timedelta(days=10), contact_after=1)  # outside the window


RANGE = {"from": "2026-12-20", "to": "2026-12-21"}


async def fetch(app: FastAPI, **params: str) -> dict:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://test") as http:
        response = await http.get("/api/metrics", params=RANGE | params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_every_figure_equals_the_hand_computed_value(world) -> None:
    await seed_set(world)
    m = await fetch(world.app)
    assert (m["attempted"], m["contacted"], m["replied"], m["resolved"], m["rescued"]) == (6, 5, 3, 3, 2)
    assert m["reattempt_success_rate"] == 0.3333
    assert m["by_outcome"] == {
        "rescued_reattempt": 1,
        "rescued_address": 0,
        "rescued_prepaid": 1,
        "rto": 1,
        "opted_out": 0,
        "abuse_closed": 0,
        "off_topic_closed": 0,
        "closed_in_tms": 0,
        "handed_over": {"no_reply": 1},
    }
    # new and contacted: 10, 50, 20, 40 minutes; two of four within 30
    assert m["time_to_first_contact"] == {
        "new_ndrs": {"p50": 1800.0, "p90": pytest.approx(2820.0), "within_30_min_pct": 50.0},
        "backlog": {"p50": 6000.0},
    }
    # resolved (not the handover): 20, 60, 100 from contact; 30, 110, 140 from the attempt
    assert m["time_to_resolve"] == {
        "p50": 3600.0,
        "p90": pytest.approx(5520.0),
        "from_failed_attempt_p50": 6600.0,
    }
    assert m["cost"] == {
        "currency": "USD",
        "total": {"low": 4.0, "high": 8.0},
        "rescued_cost": {"low": 1.5, "high": 3.0},
        "non_rescued_cost": {"low": 2.5, "high": 5.0},
        "avg_cost_per_attempt": {"low": 0.66666667, "high": 1.33333333},
        "effective_cost_per_rescue": {"low": 2.0, "high": 4.0},
        "target_per_rescue": 0.111,
        "target_met": False,
    }
    assert m["by_channel"]["webchat"]["attempted"] == 5
    assert m["by_channel"]["eval"]["attempted"] == 1
    assert m["by_channel"]["eval"]["rescued"] == 1


async def test_an_off_topic_close_is_resolved_and_not_rescued(world) -> None:  # SD-62
    await seed(world, contact_after=10, resolved_after=20, outcome="off_topic_closed", replied=True)
    await seed(world, opened=None, outcome="handed_over", reason="not_fixable")  # nothing was sent
    m = await fetch(world.app)
    assert (m["attempted"], m["resolved"], m["rescued"]) == (1, 1, 0)
    assert m["by_outcome"]["off_topic_closed"] == 1 and m["by_outcome"]["handed_over"] == {}
    assert m["time_to_resolve"]["p50"] == 1200.0


async def test_open_ndrs_are_counted_now_and_leave_out_the_handled(world) -> None:  # SD-55
    await seed_set(world)  # eight NDRs, all open, one of them eval and brand Other
    async with world.db.tx() as tx:
        ids = [r["ndr_id"] for r in await tx.fetch("SELECT ndr_id FROM ndr_event ORDER BY ndr_id")]
        await tx.execute("UPDATE ndr_event SET handled_by_us = true WHERE ndr_id = $1", ids[0])
        await tx.execute("UPDATE ndr_event SET tms_status = 'closed' WHERE ndr_id = $1", ids[1])
    m = await fetch(world.app)
    assert m["open_ndrs"] == 6  # the window does not matter: outside and never-started ones count
    assert m["by_channel"]["eval"]["open_ndrs"] == 1
    assert m["by_channel"]["webchat"]["open_ndrs"] == 5
    assert (await fetch(world.app, brand="Other", to="2026-12-23"))["open_ndrs"] == 1


async def test_filters_and_unpriced_calls(world) -> None:
    await seed_set(world)
    app = world.app
    web = await fetch(app, channel="webchat")
    assert (web["attempted"], web["channel"]) == (5, "webchat")
    assert web["by_channel"]["eval"]["attempted"] == 1
    other = await fetch(app, brand="Other")
    assert (other["attempted"], other["by_channel"]["webchat"]["attempted"]) == (1, 0)
    empty = await fetch(app, brand="Nobody")
    assert empty["attempted"] == 0 and empty["reattempt_success_rate"] is None
    assert empty["time_to_resolve"]["p50"] is None
    assert empty["cost"]["total"] == {"low": 0.0, "high": 0.0}

    await seed(world, contact_after=5, costs=(None,))
    later = await fetch(app, to="2026-12-22")  # another window, so not the cached figures
    assert later["cost"]["total"] is None and later["cost"]["target_met"] is None
