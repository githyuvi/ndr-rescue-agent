"""Phase 04 against a real PostgreSQL: cost, timeline and alert rows of each LLM call."""

import json
from decimal import Decimal

from app.config import Settings
from app.core.clock import SystemClock
from app.core.crypto import Crypto
from app.core.deadline import Deadline
from app.core.enums import Flow, ReasonReading
from app.core.ids import new_ulid
from app.core.records import ConversationRef, NewConversation, NewNdr, Sealed
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.shipments import NdrRepo, ShipmentRepo
from app.llm.registry import DEEPSEEK_FLASH
from app.llm.types import ProviderError, ProviderResult
from app.recorder.recorder import Recorder
from app.understanding.gateway import LlmGateway
from app.understanding.masker import KnownPII, Masker
from app.understanding.schema import GatewayError, Intent, ReasonInput, UnderstandInput

CRYPTO = Crypto(Settings(_env_file=None, pii_encryption_key="A" * 43 + "=").pii_encryption_key)
TENANT = "abcd1234"
GOOD = {
    "language": "hinglish", "intent": "schedule", "day_kind": "relative", "offset_days": 1, "weekday": None,
    "cal_day": None, "cal_month": None, "slot": "evening", "clock_time": None, "refusal_reason": None,
    "confidence": 0.9,
}  # fmt: skip


class ScriptedProvider:
    name, model, spec = "deepseek", "deepseek-flash", DEEPSEEK_FLASH

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)

    async def complete_json(self, **kwargs):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return ProviderResult(outcome, "deepseek-flash", 1000, 200, 0, 7, "req-1")


async def seed_conversation(db) -> ConversationRef:
    clock = SystemClock()
    async with db.tx() as tx:
        contact = await ContactRepo(CRYPTO).upsert(tx, TENANT, "9876500001", "Asha", "hi")
        await ShipmentRepo().ensure(tx, TENANT, "AWB1")
        await NdrRepo().upsert(
            tx,
            NewNdr(
                tenant_ref=TENANT, ndr_id="NDR1", ndr_seq=1, awb="AWB1", brand="BrandA",
                reason_code="FUTURE_DELIVERY_REQUESTED", attempt_no=1, attempted_at=clock.now(),
                payment_mode="COD", cod_amount=Decimal("499.00"), contact_id=contact.id,
                address=Sealed.model_validate(CRYPTO.seal("{}")), items=[],
                first_contact_deadline=clock.now(), is_new=True,
            ),  # fmt: skip
        )
        row = await ConversationRepo().insert(
            tx,
            NewConversation(
                id=new_ulid(), tenant_ref=TENANT, ndr_id="NDR1", channel="webchat", flow=Flow.RESCHEDULE
            ),
        )
    return ConversationRef(row.id, TENANT, "NDR1", "AWB1")


async def understand(db, ref: ConversationRef, *outcomes):
    settings = Settings(_env_file=None)
    clock = SystemClock()
    gateway = LlmGateway(ScriptedProvider(*outcomes), Recorder(), db, clock, settings)
    known = KnownPII(("Asha",), "9876500001", "12 MG Road", "Pune", "411001")
    inp = UnderstandInput(
        message=Masker().mask("Asha here, kal shaam ko 9876500001", known)[0],
        flow="reschedule",
        state="OPENED",
    )
    return await gateway.understand(inp, conversation=ref, deadline=Deadline.after(clock, 20))


async def rows(db, sql: str, *args):
    async with db.tx() as tx:
        return await tx.fetch(sql, *args)


async def test_cost_and_timeline_rows_for_each_call(db):
    ref = await seed_conversation(db)
    out = await understand(db, ref, "not json", json.dumps(GOOD))
    assert out.intent is Intent.SCHEDULE

    costs = await rows(db, "SELECT * FROM cost_record ORDER BY id")
    columns = ("conversation_id", "component", "cost_usd_low", "cost_usd_high", "latency_ms")
    assert [tuple(c[k] for k in columns) for c in costs] == [
        (ref.conversation_id, "llm", Decimal("0.00027000"), Decimal("0.00054000"), 7)
    ] * 2
    assert costs[0]["units"] == {
        "provider": "deepseek", "model": "deepseek-flash", "input": 1000, "output": 200, "cache_hit": 0,
    }  # fmt: skip

    events = await rows(db, "SELECT * FROM timeline_event ORDER BY id")
    assert [e["type"] for e in events] == ["LLM_CALL", "LLM_CALL", "INTENT"]
    assert {(e["awb"], e["ndr_id"], e["conversation_id"], e["source"]) for e in events} == {
        ("AWB1", "NDR1", ref.conversation_id, "agent")
    }
    assert events[0]["details"]["code"] == "invalid_output" and events[1]["details"]["ok"] is True
    assert events[2]["details"] == {"intent": "schedule", "language": "hinglish", "confidence": 0.9}

    stored = json.dumps([dict(r) for r in [*costs, *events]], default=str)
    assert "Asha" not in stored and "9876500001" not in stored


async def test_cost_and_timeline_rows_of_an_unfamiliar_reason(db):
    ref = await seed_conversation(db)
    clock = SystemClock()
    answer = json.dumps({"reading": "NOT_FIXABLE", "confidence": 0.9})
    gateway = LlmGateway(ScriptedProvider(answer), Recorder(), db, clock, Settings(_env_file=None))
    known = KnownPII(("Asha",), "9876500001", "12 MG Road", "Pune", "411001")
    code, remark = (Masker().mask(t, known)[0] for t in ("PARCEL_DAMAGED", "Asha, 9876500001: box torn"))
    out = await gateway.read_reason(
        ReasonInput(code=code, remark=remark), conversation=ref, deadline=Deadline.after(clock, 20)
    )
    assert out is ReasonReading.NOT_FIXABLE

    costs = await rows(db, "SELECT component, cost_usd_low FROM cost_record")
    assert [tuple(c) for c in costs] == [("llm", Decimal("0.00027000"))]
    events = await rows(db, "SELECT type, details FROM timeline_event ORDER BY id")
    assert [e["type"] for e in events] == ["LLM_CALL", "REASON_READ"]
    assert events[0]["details"]["prompt"] == "read_reason_v1"
    assert events[1]["details"] == {"reading": "NOT_FIXABLE", "confidence": 0.9}


async def test_misconfigured_alert_is_raised_then_cleared(db):
    ref = await seed_conversation(db)
    out = await understand(db, ref, ProviderError("misconfigured"))
    assert out == GatewayError(kind="misconfigured")
    active = "SELECT kind, detail FROM alert WHERE cleared_at IS NULL"
    assert [(a["kind"], a["detail"]) for a in await rows(db, active)] == [
        ("llm_misconfigured", {"provider": "deepseek"})
    ]
    assert await rows(db, "SELECT 1 FROM cost_record") == []
    assert len(await rows(db, "SELECT 1 FROM timeline_event WHERE type = 'LLM_CALL'")) == 1

    await understand(db, ref, json.dumps(GOOD))
    assert await rows(db, active) == []
