"""PII canary: seeded fake names, phones and addresses are driven through real conversations on the
live (web chat and worker) and eval paths, and must not reach a model prompt, a log line, the
timeline, an event stream, an alert or the job table. Then ``purge-raw-pii`` removes them from
storage too. Fake model and fake TMS; needs nothing under local/.
"""

import asyncio
import contextlib
import io
import json
import logging
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app import cli
from app import web as web_process
from app import worker as worker_process
from app.api.auth import hash_password
from app.config import Settings
from app.core.clock import IST, SystemClock
from app.core.crypto import Crypto
from app.core.logging import configure_logging
from app.db.pool import Database
from app.db.repos.access import UserRepo
from app.domain.brands import seed_brands
from app.jobs.purge import PURGED, Purger
from app.llm.registry import DEEPSEEK_FLASH
from app.llm.types import ProviderError, ProviderResult
from app.recorder.events import CHAT_EVENTS, RESCUE_EVENTS
from app.tms.client import make_http_client

from .fake_tms import FakeTms
from .test_chat_api import open_stream, serving
from .test_conversation import GRADER, KEY, OWN, bookable_day, wire

CRYPTO = Crypto(SecretStr(KEY))
PASSWORD = "demo-only-test-password"

NAME = "Zorawar Canaryson"
PHONE = "9123456780"
EVAL_PHONE = "9234567801"
LINE1 = "77 Quillfeather Canary Marg"
PINCODE = "411037"
NEW_ADDRESS = "Flat 9, Bluepeacock Towers, near Marigold Fountain, Pune 560103"
CANARIES = (
    "zorawar", "canaryson", PHONE, "91234 56780", "91234-56780", EVAL_PHONE,
    "quillfeather", "bluepeacock", "marigold", PINCODE, "560103", "wrenx",
)  # fmt: skip
# A reason code nobody knows opens with the general question, which shows the address (SD-59). The
# short part is one that the masker would leave alone if it did not know the shown address.
GENERAL_LINE1 = "77, Wrenx, Quillfeather Canary Marg"
GENERAL_REASON = f"zz9 {NAME}"
GENERAL_REMARK = f"{NAME} not at Quillfeather Canary Marg {PINCODE}, rang 92345-67801"


def leaks(text: str) -> list[str]:
    lowered = str(text).lower()
    return [canary for canary in CANARIES if canary.lower() in lowered]


class SpyProvider:
    """Records every prompt. Answers by a phrase of the (masked) message."""
    spec = DEEPSEEK_FLASH

    name = "scripted"
    model = "scripted-1"

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.reasons: list[dict] = []

    async def complete_json(self, *, system, user, schema, timeout_s) -> ProviderResult:
        self.prompts += [system, user]
        asked = json.loads(user)
        if "message" not in asked:
            self.reasons.append(asked)
            answer = {"reading": "UNKNOWN", "confidence": 0.9}
            return ProviderResult(json.dumps(answer), self.model, 10, 5, 0, 1, None)
        message = asked["message"].lower()
        if "outage" in message:
            raise ProviderError("misconfigured")
        if "garbled" in message:  # an unusable answer that quotes the request
            return ProviderResult(f"I cannot: {user} {NAME} {PHONE}", self.model, 10, 5, 0, 1, None)
        if "day after tomorrow" in message:
            answer = wire("schedule", day_kind="relative", offset_days=2, slot="morning")
        elif "tomorrow morning" in message:
            answer = wire("schedule", day_kind="relative", offset_days=1, slot="morning")
        elif "tomorrow evening" in message:
            answer = wire("schedule", day_kind="relative", offset_days=1, slot="evening")
        else:
            answer = wire("unclear")
        return ProviderResult(json.dumps(answer), self.model, 10, 5, 0, 1, None)


@pytest.fixture
def logs():
    """Everything the application would write as log output, in its real format."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    stream = io.StringIO()
    configure_logging("web", stream=stream)
    try:
        yield stream
    finally:
        root.handlers, root.level = handlers, level


@pytest.fixture
async def stack(db: Database, logs):
    clock = SystemClock()
    fake = FakeTms(clock)
    await fake.start()
    now = clock.now().isoformat()
    ours, graders = (OWN, PHONE, ("LIVE1",)), (GRADER, EVAL_PHONE, ("EVAL1", "EVAL2", "EVAL3"))
    for key, phone, shipments in (ours, graders):
        tenant = fake.add_tenant(key, shipments=0)
        for awb in shipments:
            reason = "ADDRESS_ISSUE" if awb == "EVAL2" else "CUSTOMER_NOT_REACHABLE"
            tenant.add(awb, now, reason, name=NAME, phone=phone)
            line1 = GENERAL_LINE1 if awb == "EVAL3" else LINE1
            address = {"line1": line1, "city": "Pune", "pincode": PINCODE}
            tenant.ndrs[awb]["address"] = dict(address)
            tenant.shipments[awb]["address"] = dict(address)
        if key == GRADER:
            tenant.ndrs["EVAL3"] |= {"reason_code": GENERAL_REASON, "courier_remark": GENERAL_REMARK}
        else:  # feed records nobody can use: a phone number that is none, and no id at all
            tenant.add("BAD1", now, GENERAL_REASON, name=NAME, phone=f"{PHONE} {EVAL_PHONE}")
            tenant.add("BAD2", now, GENERAL_REASON, name=NAME, phone=phone)
            del tenant.ndrs["BAD2"]["ndr_id"]
    await seed_brands(db)
    async with db.tx() as tx:
        await UserRepo().upsert(tx, "lead", hash_password(PASSWORD), "ops_lead")
    settings = Settings(
        tms_api_key=SecretStr(OWN),
        tms_base_url=fake.url,
        pii_encryption_key=SecretStr(KEY),
        eval_hooks_enabled=True,
        _env_file=None,
    )
    provider = SpyProvider()
    notified: list[str] = []
    listener = await db.connect_dedicated()
    for channel in (RESCUE_EVENTS, CHAT_EVENTS):
        await listener.add_listener(channel, lambda *args: notified.append(args[-1]))
    async with make_http_client(fake.url) as tms_http:
        web = web_process.build(settings, db, tms_http, clock, provider)
        worker = worker_process.build(settings, db, tms_http, clock, provider)
        async with serving(SimpleNamespace(hubs=web.hubs, app=web.app)) as (_, _, base):
            yield SimpleNamespace(
                db=db, fake=fake, clock=clock, provider=provider, worker=worker, base=base,
                notified=notified, logs=logs,
            )  # fmt: skip
    await listener.close()
    await fake.stop()


def ok(response: httpx.Response, status: int = 200):
    assert response.status_code == status, f"{response.request.url}: {response.status_code}"
    return response.json() if response.content else None


async def until(condition, seconds: float = 20):
    async with asyncio.timeout(seconds):
        while not (found := await condition()):  # noqa: ASYNC110  (polls over HTTP)
            await asyncio.sleep(0.05)
    return found


async def collect(stream, into: list) -> None:
    with contextlib.suppress(TimeoutError, EOFError):
        while True:
            into.append(await stream.next_event(60))


async def live_path(stack, sse: list) -> str:
    """The customer's web chat and the desk, over HTTP, with the worker running."""
    base = stack.base
    async with httpx.AsyncClient(base_url=base, timeout=30) as chat:
        login = await chat.post("/api/chat/login", json={"phone": PHONE})
        ok(login, 204)
        chat.headers["cookie"] = f"ndr_chat={login.cookies['ndr_chat']}"
        desk = httpx.AsyncClient(base_url=base, headers={"origin": base}, timeout=30)
        async with desk:
            login = await desk.post("/api/auth/login", json={"username": "lead", "password": PASSWORD})
            ok(login, 204)
            desk.headers["cookie"] = f"ndr_session={login.cookies['ndr_session']}"
            stop = asyncio.Event()
            worker = asyncio.create_task(worker_process.run(stack.worker, stack.db, stop))
            try:
                async with (
                    open_stream(base, "/api/chat/stream", cookie=chat.headers["cookie"]) as chat_live,
                    open_stream(base, "/api/stream", cookie=desk.headers["cookie"]) as desk_live,
                ):
                    await chat_live.ready()
                    await desk_live.ready()
                    readers = [asyncio.create_task(collect(s, sse)) for s in (chat_live, desk_live)]

                    async def threads():
                        return ok(await chat.get("/api/chat/threads"))

                    thread = (await until(threads))[0]["id"]
                    url = f"/api/chat/threads/{thread}/messages"

                    async def messages():
                        return ok(await chat.get(url))["items"]

                    async def say(text: str) -> None:
                        """Send one message and wait for the agent's answer."""
                        before = sum(not m["mine"] for m in await messages())
                        ok(await chat.post(url, json={"client_message_id": str(uuid4()), "text": text}), 202)

                        async def answered():
                            return sum(not m["mine"] for m in await messages()) > before

                        await until(answered)

                    await until(messages)
                    await say(f"garbled, this is {NAME} speaking, ring 91234-56780")
                    await say(f"I moved: {NEW_ADDRESS}. Deliver there")  # an address nobody asked for
                    await say(f"this is {NAME} speaking, ९१२३४५६७८० {bookable_day(2)} morning")
                    await say("haan")

                    here = f"/api/conversations/{thread}"
                    detail = ok(await desk.get(here))
                    ok(await desk.post(f"{here}/takeover", headers={"if-match": str(detail["version"])}))
                    ok(await desk.post(f"{here}/messages", json={"text": f"Calling {NAME} on {PHONE}"}), 201)
                    refused = {"action": "address", "payload": {
                        "line1": "Flat 9, Bluepeacock Towers", "landmark": "Marigold Fountain",
                        "pincode": "560103",
                    }}  # fmt: skip
                    ok(await desk.post(f"{here}/actions", json=refused), 202)
                    ok(await desk.post(f"{here}/handback"))
                    note = f"spoke to {NAME} at {LINE1}, phone {PHONE}"
                    ok(await desk.post(f"{here}/ops-resolved", json={"note": note}))
                    sse.append(ok(await desk.get("/api/alerts")))
                    await asyncio.sleep(0.5)  # let the streams deliver what is left
                    for reader in readers:
                        reader.cancel()
                    await asyncio.gather(*readers, return_exceptions=True)
            finally:
                stop.set()
                async with asyncio.timeout(15):
                    await worker
    return thread


async def eval_path(stack) -> list[str]:
    """The grader conversations: the general question, a re-attempt with a rejected write, and an
    address change."""
    ids = []
    async with httpx.AsyncClient(base_url=stack.base, timeout=60) as http:

        async def start(awb: str) -> str:
            body = {"awb": awb, "tms_api_key": GRADER}
            started = ok(await http.post("/api/eval/conversations", json=body), 201)
            ids.append(started["conversation_id"])
            return ids[-1]

        async def say(cid: str, text: str) -> None:
            ok(await http.post(f"/api/eval/conversations/{cid}/messages", json={"text": text}))

        general = await start("EVAL3")
        await say(general, "is Wrenx, Quillfeather Canary Marg, Pune 411037 on the way?")
        await say(general, f"yes, come {bookable_day(1)} evening")

        first = await start("EVAL1")
        await say(first, f"outage! my name is {NAME} and my number is {EVAL_PHONE}")
        await say(first, f"I am at {LINE1}, {PINCODE}. Come {bookable_day(1)} evening")
        stack.fake.script.extend(["500"] * 6)  # the write and its check fail: the outcome stays open
        await say(first, "yes")
        await say(first, "STOP")

        second = await start("EVAL2")
        await say(second, f"{NAME} here. {NEW_ADDRESS}. Call {EVAL_PHONE}")
        await say(second, "yes")
    return ids


async def rows(db: Database, table: str) -> str:
    async with db.tx() as tx:
        return "\n".join(r[0] for r in await tx.fetch(f"SELECT t::text FROM {table} t"))


async def stored_plaintext(db: Database) -> list[str]:
    """Every raw customer value in the database, decrypted."""
    values = []
    async with db.tx() as tx:
        for table, column in (
            ("customer_contact", "name_enc"), ("customer_contact", "phone_enc"),
            ("ndr_event", "address_enc"), ("conversation", "draft_enc"), ("write_action", "payload_enc"),
            ("feed_item_parked", "payload_enc"),
        ):  # fmt: skip
            found = await tx.fetch(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL")
            values += [CRYPTO.open(r[0]) for r in found]
        values += [r[0] for r in await tx.fetch("SELECT text FROM message WHERE text IS NOT NULL")]
        values += [r[0] for r in await tx.fetch("SELECT content::text FROM message")]
        for remark, code in await tx.fetch("SELECT courier_remark, reason_code FROM ndr_event"):
            values += [value for value in (remark, code) if value is not None]
    return values


async def test_no_seeded_pii_leaves_the_database_and_the_purge_removes_it(stack, monkeypatch, capsys) -> None:
    sse: list = []
    live = await live_path(stack, sse)
    evals = await eval_path(stack)

    # positive controls: the run really carried the canaries, and reached every channel checked below
    raw = "\n".join(await stored_plaintext(stack.db)).lower()
    for canary in ("zorawar", PHONE, "quillfeather", "bluepeacock", "marigold", PINCODE, "560103", "wrenx"):
        assert canary.lower() in raw, canary
    async with stack.db.tx() as tx:
        opener = await tx.fetchval(
            "SELECT text FROM message WHERE conversation_id = $1 AND kind = 'opener'", evals[0]
        )
    assert "Wrenx, Quillfeather Canary Marg, Pune 411037" in opener
    [reason] = stack.provider.reasons
    assert "zz9" in reason["reason_code"] and "[phone number]" in reason["courier_remark"]
    prompts = "\n".join(stack.provider.prompts)
    assert "[customer name]" in prompts and "[phone number]" in prompts and "[address]" in prompts
    timeline = await rows(stack.db, "timeline_event")
    for event in ("LLM_CALL", "WRITE_ATTEMPT", "WRITE_CONFIRMED", "OPS_RESOLVED", "TAKEOVER"):
        assert event in timeline, event
    alerts = await rows(stack.db, "alert")
    assert "feed_items_parked" in alerts and "NDRBAD1" in alerts
    assert (await rows(stack.db, "feed_item_parked")).count("\n") == 1  # two rows
    logged = stack.logs.getvalue()
    assert alerts and "tms.request" in logged and "llm.call" in logged
    assert stack.notified and len(sse) > 1
    assert stack.fake.applied["LIVE1", "reattempt"] == 1

    channels = {
        "llm prompts": prompts,
        "logs": logged,
        "timeline": timeline,
        "sse": json.dumps(sse, default=str, ensure_ascii=False),
        "notify": "\n".join(stack.notified),
        "alerts": alerts,
        "jobs": await rows(stack.db, "job"),
        "cost records": await rows(stack.db, "cost_record"),
    }
    assert {name: found for name, text in channels.items() if (found := leaks(text))} == {}

    await purge_and_check(stack, [live, *evals], monkeypatch, capsys)


async def purge_and_check(stack, conversation_ids, monkeypatch, capsys) -> None:
    db = stack.db
    timeline = await rows(db, "timeline_event")
    everything = await stored_plaintext(db)
    purger = Purger(db, CRYPTO, batch=1)  # several batches
    past, future = stack.clock.now() - timedelta(days=1), stack.clock.now() + timedelta(days=1)
    async with db.tx() as tx:  # as if the contacts had been made before the cut-off
        await tx.execute("UPDATE customer_contact SET created_at = $1", past - timedelta(days=1))

    nothing = await purger.run(past, apply=True)  # nothing is that old
    assert (nothing.conversations, nothing.messages, nothing.contacts, nothing.ndrs) == (0, 0, 0, 0)

    dry = await purger.run(future)
    assert dry.messages and dry.writes and dry.ndrs == 4 and dry.contacts == 2 and dry.parked == 2
    assert sorted(await stored_plaintext(db)) == sorted(everything)  # a dry run changes nothing

    # the command: a dry run unless --apply, against the database of the settings it loads
    settings = Settings(database_url=db._url, pii_encryption_key=SecretStr(KEY), _env_file=None)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    today = stack.clock.now().astimezone(IST).date()
    for bad in (["purge-raw-pii"], ["purge-raw-pii", "--before", (today + timedelta(days=1)).isoformat()]):
        with pytest.raises(SystemExit):
            await asyncio.to_thread(cli.main, bad)
    async with db.tx() as tx:  # make everything older than today
        await tx.execute(
            "UPDATE conversation SET lease_until = NULL, updated_at = $1, "
            "resolved_at = least(resolved_at, $1)",
            past - timedelta(days=1),
        )
        await tx.execute("UPDATE feed_item_parked SET last_seen_at = $1", past - timedelta(days=1))
    capsys.readouterr()
    command = ["purge-raw-pii", "--before", today.isoformat()]
    await asyncio.to_thread(cli.main, command)
    assert "dry run" in capsys.readouterr().out
    assert sorted(await stored_plaintext(db)) == sorted(everything)
    await asyncio.to_thread(cli.main, [*command, "--apply"])
    assert capsys.readouterr().out.startswith("purged:")

    left = await stored_plaintext(db)
    assert await rows(db, "feed_item_parked") == ""
    assert leaks("\n".join(left)) == []
    assert PURGED in left
    # what a reason says stays readable, also one of our own codes
    assert {"CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE"} < set(left) and any("zz9" in v for v in left)
    assert await rows(db, "timeline_event") == timeline
    again = await purger.run(future, apply=True)
    assert (again.messages, again.drafts, again.writes, again.ndrs, again.contacts) == (0, 0, 0, 0, 0)

    # the console still reads a purged conversation
    async with httpx.AsyncClient(base_url=stack.base, headers={"origin": stack.base}) as desk:
        login = await desk.post("/api/auth/login", json={"username": "lead", "password": PASSWORD})
        desk.headers["cookie"] = f"ndr_session={login.cookies['ndr_session']}"
        for conversation_id in conversation_ids:
            detail = ok(await desk.get(f"/api/conversations/{conversation_id}"))
            assert detail["customer"]["phone"] == PURGED and leaks(json.dumps(detail)) == []
    # the suppression list outlives the purge
    async with db.tx() as tx:
        assert await tx.fetchval(
            "SELECT bool_or(opted_out) FROM customer_contact WHERE phone_hash = $1",
            CRYPTO.phone_hash(EVAL_PHONE),
        )
