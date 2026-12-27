"""Plays one case through the real application, over the eval hooks (LLD 10 §3.9)."""

import asyncio
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from app.core.clock import IST
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo

from .cases import Case, Step
from .catalogue import Catalogue, _merge
from .checks import Moment, Played, Reply
from .times import at, fill

CASE_TIMEOUT_S = 180


def record_of(case: Case, catalogue: Catalogue) -> dict[str, Any]:
    event = case.new_event or catalogue.sample(case.ndr)
    return dict(event.record)


def _private(case: Case, record: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    customer, address = record.get("customer") or {}, record.get("address") or {}
    values = [customer.get("phone"), address.get("line1"), address.get("pincode"), *case.private]
    return [str(v) for v in values if v], str(customer.get("name") or "").split()


async def play(s, case: Case, catalogue: Catalogue, monday: date, attempt: int = 1) -> Played:
    """``s`` is a stack of the harness. Each case has its own key, so its own copy of the TMS, and a new
    ``attempt`` starts from nothing again."""
    start = at(monday, case.start)
    today = start.astimezone(IST).date()
    await s.clock.set(start)
    async with s.db.tx() as tx:  # reminders of the chats before this one
        await tx.execute("DELETE FROM job")
    s.fake.script.clear()
    event = case.new_event or catalogue.sample(case.ndr)
    record = event.at(start)
    if case.ndr is not None:  # the chat starts when the delivery has just failed
        record["attempted_at"] = (start - timedelta(minutes=case.minutes_ago)).isoformat()
    key, awb = f"simulated-demo-key-{case.id}-{attempt}", record["awb"]
    tenant = s.fake.add_tenant(key, shipments=0)
    for one in (record, *(_merge(record, changes) for changes in case.also)):
        tenant.load(one)
    s.provider.protect(*_private(case, record))
    leaks, calls = s.provider.leaks, s.provider.calls

    opener, moments, conversation, error = Moment(None), [], "", None
    seen: set[str] = set()
    waiting: list[str] = []

    async def now(said: str | None) -> Moment:
        async with s.db.tx() as tx:
            conv = await ConversationRepo().get(tx, conversation)
            rows = await MessageRepo().list_for_conversation(tx, conversation)
        fresh = [m for m in rows if m.direction == "out" and m.id not in seen]
        seen.update(m.id for m in fresh)
        return Moment(
            said,
            tuple(Reply(m.text or "", str(m.kind), tuple(m.content.get("templates", ()))) for m in fresh),
            {op: n for (one, op), n in s.fake.applied.items() if one == awb},
            conv.state.value,
            conv.outcome.value if conv.outcome else None,
            conv.outcome_reason,
            conv.needs_ops_reason if conv.needs_ops else None,
        )

    async def take(step: Step) -> None:
        if step.tms is not None:
            s.fake.script.extend(step.tms)
        elif step.wait is not None:
            await s.clock.sleep(step.wait * 60)
            while await s.worker.runner.run_one():
                pass
            moments.append(await now(None))
            waiting.extend(r.text for r in moments[-1].replies)
        else:
            text = fill(step.say, today)
            url = f"/api/eval/conversations/{conversation}/messages"
            answer = await s.http.post(url, json={"text": text})
            if answer.status_code != 200:
                raise RuntimeError(f"message: HTTP {answer.status_code}")
            moments.append(await now(text))
            sent = waiting + [r.text for r in moments[-1].replies]  # reminders come with the next answer
            waiting.clear()
            if [m["text"] for m in answer.json()["messages"]] != sent:
                raise RuntimeError("the eval response is not what was sent")

    for operation in ("reattempt", "address", "payment-mode", "rto", "opt-out"):
        s.fake.applied.pop((awb, operation), None)  # a case that is played again
    try:
        async with asyncio.timeout(CASE_TIMEOUT_S):
            answer = await s.http.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
            if answer.status_code != 201:
                raise RuntimeError(f"start: HTTP {answer.status_code}")
            conversation = answer.json()["conversation_id"]
            opener = await now(None)
            for step in case.chat:
                await take(step)
    except Exception as exc:  # one broken chat is a failure, not the end of the run
        error = f"{type(exc).__name__}: {exc}"[:200]
    understood = None
    if conversation:
        async with s.db.tx() as tx:
            reading = (await ConversationRepo().get(tx, conversation)).understood_reason
            understood = reading.value if reading else None
    return Played(
        opener=opener,
        moments=tuple(moments),
        shipment=dict(tenant.shipments[awb]),
        today=today,
        understood=understood,
        leaks=s.provider.leaks - leaks,
        llm_calls=s.provider.calls - calls,
        error=error,
    )
