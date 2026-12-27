"""The feed test: the real poller loads all 4,000 NDRs, and every one gets the right first contact."""

import asyncio
from collections import Counter
from datetime import datetime
from typing import Any

from app.domain.reasons import known_reason

from .catalogue import PARKED, Catalogue, Event
from .checks import opens_in

OWN = "simulated-demo-key-own"
OPENERS = {
    "CUSTOMER_NOT_REACHABLE": "opener.CUSTOMER_NOT_REACHABLE",
    "FUTURE_DELIVERY_REQUESTED": "opener.FUTURE_DELIVERY_REQUESTED",
    "ADDRESS_ISSUE": "opener.ADDRESS_ISSUE",
    "COD_NOT_READY": "opener.COD_NOT_READY",
    "CUSTOMER_REFUSED": "opener.CUSTOMER_REFUSED",
    "UNKNOWN": "opener.general",
}
_ROWS = """
SELECT n.ndr_id, c.state, c.outcome_reason, c.understood_reason, c.language,
       (SELECT array_agg(m.content->'templates'->>0) FROM message m
         WHERE m.conversation_id = c.id AND m.direction = 'out') AS sent
  FROM ndr_event n LEFT JOIN conversation c ON c.tenant_ref = n.tenant_ref AND c.ndr_id = n.ndr_id
"""


def _judge(event: Event, row: Any | None, parked: set[str]) -> str | None:
    """What is wrong with one NDR after the load, or None."""
    if PARKED in event.readings:
        return None if event.id in parked and row is None else "an unusable record was not parked"
    if row is None:
        return "parked although it is usable" if event.id in parked else "not stored"
    known = known_reason(str(event.record.get("reason_code") or ""))
    reading = known.value if known else row["understood_reason"]
    if reading not in event.readings:
        return f"read as {reading}, expected {' or '.join(sorted(event.readings))}"
    sent = list(row["sent"] or ())
    if reading == "NOT_FIXABLE":
        return None if not sent and row["outcome_reason"] == "not_fixable" else "not left to ops in silence"
    if sent != [OPENERS[reading]]:
        return f"sent {sent or 'nothing'}, expected {OPENERS[reading]}"
    wanted = opens_in(event.record["customer"].get("preferred_language"))
    return None if row["language"] == wanted else f"opened in {row['language']}, expected {wanted}"


async def load(s, catalogue: Catalogue, start: datetime, *, parallel: int = 8) -> dict[str, Any]:
    """``s`` is a stack whose worker polls the tenant ``OWN``."""
    tenant = s.fake.add_tenant(OWN, shipments=0)
    events = catalogue.all()
    for event in events:
        tenant.load(event.at(start))
    s.provider.protect([])
    poller = s.worker.poller
    try:
        while not await _loaded(s):
            await s.clock.sleep(max(await poller.step(), 0.05))
    finally:
        await poller.close()
    minutes = (s.clock.now() - start).total_seconds() / 60

    async def work() -> None:
        while await s.worker.runner.run_one():
            pass

    await asyncio.gather(*(work() for _ in range(parallel)))
    async with s.db.tx() as tx:
        rows = {row["ndr_id"]: row for row in await tx.fetch(_ROWS)}
        parked = {row["ndr_id"] for row in await tx.fetch("SELECT ndr_id FROM feed_item_parked")}
    wrong = [
        {
            "ndr": event.id,
            "family": event.family,
            "code": event.record.get("reason_code"),
            "remark": event.record.get("courier_remark"),
            "problem": problem,
        }
        for event in events
        if (problem := _judge(event, rows.get(event.id), parked))
    ]
    total = Counter(event.family for event in events)
    failed = Counter(row["family"] for row in wrong)
    return {
        "events": len(events),
        "passed": len(events) - len(wrong),
        "stored": len(rows),
        "parked": len(parked),
        "virtual_minutes_to_load": round(minutes, 1),
        "feed_requests": sum(path == "/v1/ndr" for _, path in s.fake.requests),
        "families": {f: {"passed": n - failed[f], "total": n} for f, n in total.items()},
        "wrong": wrong,
    }


async def _loaded(s) -> bool:
    async with s.db.tx() as tx:
        return bool(await tx.fetchval("SELECT load_completed_at IS NOT NULL FROM poll_state"))
