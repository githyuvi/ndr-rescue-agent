"""The gateway with a fake provider, recorder and database (LLD 06 §3.5 and §6)."""

import asyncio
import json
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

import pytest

from app.config import Settings
from app.core.deadline import Deadline
from app.core.enums import AlertKind, ReasonReading, TimelineType
from app.core.errors import ConfigError
from app.core.records import ConversationRef
from app.llm.registry import DEEPSEEK_FLASH, build_provider
from app.llm.types import CostRange, ProviderError, ProviderResult
from app.recorder.details import check_details
from app.understanding.gateway import LlmGateway
from app.understanding.masker import KnownPII, Masker
from app.understanding.schema import (
    REASON_WIRE_SCHEMA,
    WIRE_SCHEMA,
    GatewayError,
    Intent,
    ReasonAnswer,
    ReasonInput,
    Understanding,
    UnderstandInput,
)

REF = ConversationRef("conv1", "abcd1234", "NDR1", "AWB1")
KNOWN = KnownPII(("Asha",), "9876500001", "12 MG Road", "Pune", "411001")
SYSTEM_PROMPT = DEEPSEEK_FLASH.prompt.system
REASON_PROMPT = DEEPSEEK_FLASH.reason_prompt.system
GOOD = {
    "language": "hinglish", "intent": "schedule", "day_kind": "relative", "offset_days": 1, "weekday": None,
    "cal_day": None, "cal_month": None, "slot": "evening", "clock_time": None, "refusal_reason": None,
    "confidence": 0.9,
}  # fmt: skip


def result(text: str | None = None, model: str = "fake-model") -> ProviderResult:
    return ProviderResult(json.dumps(GOOD) if text is None else text, model, 100, 20, 64, 12, "req-1")


class FakeProvider:
    name, model, spec = "deepseek", "deepseek-flash", DEEPSEEK_FLASH

    def __init__(self, *outcomes) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    async def complete_json(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if callable(outcome):
            return await outcome()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeRecorder:
    """Validates details with the real rule, so free text would fail here too."""

    def __init__(self) -> None:
        self.costs, self.prices, self.events, self.alerts, self.cleared = [], [], [], [], []

    async def cost(self, tx, *, conversation_id, units, cost, latency_ms):
        self.costs.append(check_details(units))
        self.prices.append(cost)

    async def timeline(self, tx, *, type, details, **ids):
        self.events.append((type, check_details(details)))

    async def raise_alert(self, tx, kind, detail=None):
        self.alerts.append(kind)

    async def clear_alert(self, tx, kind):
        self.cleared.append(kind)


class FakeDb:
    @asynccontextmanager
    async def tx(self):
        yield object()


@pytest.fixture
def run(clock):
    async def call(*outcomes, seconds: float = 30.0, text: str = "kal shaam ko aana"):
        provider, recorder = FakeProvider(*outcomes), FakeRecorder()
        gateway = LlmGateway(provider, recorder, FakeDb(), clock, Settings(_env_file=None))
        inp = UnderstandInput(
            message=Masker().mask(text, KNOWN)[0],
            recent_turns=(("agent", Masker().mask_outbound("Deliver to 12 MG Road?", KNOWN)),),
            flow="reschedule",
            state="OPENED",
            expecting=("day", "slot"),
        )
        out = await gateway.understand(inp, conversation=REF, deadline=Deadline.after(clock, seconds))
        return out, provider, recorder

    return call


@pytest.fixture
def read(clock):
    async def call(*outcomes, code: str = "xqzt-77", remark: str | None = None, seconds: float = 30.0):
        provider, recorder = FakeProvider(*outcomes), FakeRecorder()
        gateway = LlmGateway(provider, recorder, FakeDb(), clock, Settings(_env_file=None))
        inp = ReasonInput(
            code=Masker().mask(code, KNOWN)[0],
            remark=None if remark is None else Masker().mask(remark, KNOWN)[0],
        )
        out = await gateway.read_reason(inp, conversation=REF, deadline=Deadline.after(clock, seconds))
        return out, provider, recorder

    return call


def reading(value: str, confidence: float = 0.9) -> ProviderResult:
    return result(json.dumps({"reading": value, "confidence": confidence}))


def types(recorder) -> list[TimelineType]:
    return [t for t, _ in recorder.events]


async def test_valid_on_the_first_try(run):
    out, provider, recorder = await run(result())
    assert out.intent is Intent.SCHEDULE
    assert len(provider.calls) == 1
    assert types(recorder) == [TimelineType.LLM_CALL, TimelineType.INTENT]
    assert recorder.events[0][1] == {
        "attempt": 1, "ok": True, "provider": "deepseek", "model": "fake-model",
        "prompt": "understand_v3", "latency_ms": 12,
    }  # fmt: skip
    assert recorder.events[1][1] == {"intent": "schedule", "language": "hinglish", "confidence": 0.9}
    assert recorder.costs == [
        {"provider": "deepseek", "model": "fake-model", "input": 100, "output": 20, "cache_hit": 64}
    ]
    # 36 missed and 64 cached input tokens, 20 output: off-peak to peak
    assert recorder.prices == [CostRange(Decimal("0.00001759"), Decimal("0.00003518"))]
    assert recorder.cleared == [AlertKind.LLM_MISCONFIGURED]
    assert recorder.alerts == []


async def test_only_masked_text_is_sent_and_the_prompt_is_static(run):
    _, provider, _ = await run(result(), text="Asha, 9876500001, kal 12 MG Road Pune 411001")
    sent = provider.calls[0]
    assert sent["system"] == SYSTEM_PROMPT and sent["schema"] == WIRE_SCHEMA and sent["timeout_s"] == 8.0
    for secret in ("Asha", "9876500001", "MG Road", "Pune", "411001"):
        assert secret not in sent["user"]
    user = json.loads(sent["user"])
    assert user["today"] == "2026-12-24 Thu"
    assert user["expecting"] == ["day", "slot"] and user["flow"] == "reschedule"
    assert user["recent_turns"] == [{"role": "agent", "text": "Deliver to [address]?"}]


@pytest.mark.parametrize(
    "first",
    [
        result("not json"),
        result('{"intent": "schedule"}'),
        result("[]"),
        ProviderError("empty", usage=result("")),  # DeepSeek's blank content
        ProviderError("truncated", usage=result("{")),
    ],
)
async def test_bad_answer_then_valid(run, first):
    out, provider, recorder = await run(first, result())
    assert out.intent is Intent.SCHEDULE
    assert len(provider.calls) == 2 and len(recorder.costs) == 2
    assert [d["ok"] for t, d in recorder.events if t is TimelineType.LLM_CALL] == [False, True]


async def test_invalid_twice(run):
    out, provider, recorder = await run(result("{}"), result("{}"))
    assert out == GatewayError(kind="invalid_output")
    assert len(provider.calls) == 2 and len(recorder.costs) == 2
    assert [d["code"] for _, d in recorder.events] == ["invalid_output"] * 2


@pytest.mark.parametrize(
    ("kind", "final"),
    [
        ("timeout", "timeout"),
        ("transient", "transient"),
        ("refused", "refused"),
        ("truncated", "invalid_output"),
        ("empty", "invalid_output"),
    ],
)
async def test_provider_errors_are_retried_once(run, kind, final):
    out, provider, recorder = await run(ProviderError(kind), ProviderError(kind))
    assert out == GatewayError(kind=final)
    assert len(provider.calls) == 2
    assert recorder.costs == []  # no usage was reported
    assert [d["code"] for _, d in recorder.events] == [kind, kind]


async def test_misconfigured_is_not_retried_and_alerts(run):
    out, provider, recorder = await run(ProviderError("misconfigured"))
    assert out == GatewayError(kind="misconfigured")
    assert len(provider.calls) == 1
    assert recorder.alerts == [AlertKind.LLM_MISCONFIGURED]
    assert types(recorder) == [TimelineType.LLM_CALL]


async def test_no_time_left_means_no_call(run):
    out, provider, recorder = await run(seconds=0.5)
    assert out == GatewayError(kind="deadline")
    assert provider.calls == [] and recorder.events == []


async def test_no_time_left_for_the_retry(run, clock):
    async def slow():
        clock.advance(2.5)
        raise ProviderError("timeout")

    out, provider, _ = await run(slow, seconds=3.0)
    assert out == GatewayError(kind="deadline")
    assert provider.calls[0]["timeout_s"] == 3.0 and len(provider.calls) == 1


async def test_a_hanging_call_is_cut_off(run):
    async def hang():
        await asyncio.sleep(60)

    # the frozen clock keeps the budget, so both attempts run; real time cuts each one off
    out, provider, recorder = await run(hang, hang, seconds=1.05)
    assert out == GatewayError(kind="timeout")
    assert [d["code"] for _, d in recorder.events] == ["timeout", "timeout"]


async def test_odd_model_names_are_still_recorded(run):
    _, _, recorder = await run(result(model="models/x y"))
    assert recorder.costs[0]["model"] == "models_x_y"


async def test_nothing_from_the_model_or_customer_is_logged(run, caplog):
    caplog.set_level("DEBUG", logger="app")
    await run(result("SECRET-OUTPUT"), result("SECRET-OUTPUT"), text="SECRET-INPUT")
    logged = json.dumps([vars(r) for r in caplog.records], default=str)
    assert "llm.call" in logged
    assert "SECRET" not in logged


# ----- read_reason (SD-58) -----


async def test_a_reason_is_read(read):
    remark = "Phone switched off, no answer at door"
    out, provider, recorder = await read(reading("CUSTOMER_NOT_REACHABLE"), remark=remark)
    assert out is ReasonReading.CUSTOMER_NOT_REACHABLE
    sent = provider.calls[0]
    assert (sent["system"], sent["schema"]) == (REASON_PROMPT, REASON_WIRE_SCHEMA)
    assert json.loads(sent["user"]) == {"reason_code": "xqzt-77", "courier_remark": remark}
    assert types(recorder) == [TimelineType.LLM_CALL, TimelineType.REASON_READ]
    assert recorder.events[0][1]["prompt"] == "read_reason_v2"
    assert recorder.events[1][1] == {"reading": "CUSTOMER_NOT_REACHABLE", "confidence": 0.9}
    assert len(recorder.costs) == 1 and recorder.cleared == [AlertKind.LLM_MISCONFIGURED]


@pytest.mark.parametrize(
    ("confidence", "expected"), [(0.6, "NOT_FIXABLE"), (0.59, "UNKNOWN"), (0, "UNKNOWN")]
)
async def test_a_guess_is_unknown(read, confidence, expected):
    out, provider, recorder = await read(reading("NOT_FIXABLE", confidence))
    assert out == expected and len(provider.calls) == 1
    assert recorder.events[1][1] == {"reading": expected, "confidence": confidence}


async def test_only_masked_and_short_reason_text_is_sent(read):
    remark = "Asha 9876500001, 12 MG Road Pune 411001. " + "x" * 300
    _, provider, _ = await read(reading("UNKNOWN"), code="9876500001 " + "y" * 300, remark=remark)
    sent = json.loads(provider.calls[0]["user"])
    for secret in ("Asha", "9876500001", "MG Road", "Pune", "411001"):
        assert secret not in provider.calls[0]["user"]
    assert sent["reason_code"].startswith("[phone number] yyy")
    assert len(sent["reason_code"]) == len(sent["courier_remark"]) == 200


@pytest.mark.parametrize("remark", [None, "", "  "])
async def test_no_remark_is_null(read, remark):
    _, provider, _ = await read(reading("UNKNOWN"), remark=remark)
    assert json.loads(provider.calls[0]["user"])["courier_remark"] is None


async def test_a_reason_is_retried_recorded_and_fails_like_a_message(read):
    out, provider, recorder = await read(result("not json"), reading("ADDRESS_ISSUE"))
    assert out is ReasonReading.ADDRESS_ISSUE and len(provider.calls) == len(recorder.costs) == 2

    out, _, recorder = await read(result(), result())  # the answer to the other question
    assert out == GatewayError(kind="invalid_output")
    assert types(recorder) == [TimelineType.LLM_CALL] * 2

    out, provider, recorder = await read(ProviderError("misconfigured"))
    assert out == GatewayError(kind="misconfigured") and len(provider.calls) == 1
    assert recorder.alerts == [AlertKind.LLM_MISCONFIGURED]

    out, provider, _ = await read(seconds=0.5)
    assert out == GatewayError(kind="deadline") and provider.calls == []


# ----- prompts -----


def test_prompt_names_json_every_intent_and_every_key():
    assert "json" in SYSTEM_PROMPT
    for intent in Intent:
        assert f"`{intent.value}`" in SYSTEM_PROMPT
    for key in WIRE_SCHEMA["properties"]:
        assert f'"{key}"' in SYSTEM_PROMPT
    assert "2026-12" not in SYSTEM_PROMPT


def test_reason_prompt_names_json_every_reading_and_every_key():
    assert "json" in REASON_PROMPT
    for value in ReasonReading:
        assert f"`{value.value}`" in REASON_PROMPT and f'"{value.value}"' in REASON_PROMPT
    for key in ("reason_code", "courier_remark"):
        assert f"`{key}`" in REASON_PROMPT
    for key in REASON_WIRE_SCHEMA["properties"]:
        assert f'"{key}"' in REASON_PROMPT
    example = REASON_PROMPT.strip().splitlines()[-1]
    assert ReasonAnswer.from_wire(json.loads(example)).reading is ReasonReading.CUSTOMER_NOT_REACHABLE


def test_prompt_example_object_is_valid():
    example = SYSTEM_PROMPT.strip().splitlines()[-1]
    assert Understanding.from_wire(json.loads(example)).intent is Intent.SCHEDULE


def test_build_provider():
    provider = build_provider(Settings(_env_file=None, llm_api_key="fake-key"))
    assert (provider.name, provider.model, provider.spec) == ("deepseek", "deepseek-flash", DEEPSEEK_FLASH)


@pytest.mark.parametrize("model", ["gemini-3.8-flash", "deepseek-v4-pro", "something-else"])
def test_a_model_that_is_not_integrated_cannot_be_run(model):
    with pytest.raises(ConfigError, match="no integrated model. Integrated: .*deepseek-flash"):
        build_provider(Settings(_env_file=None, llm_model=model, llm_api_key="fake-key"))


def test_build_provider_needs_a_key():
    with pytest.raises(ConfigError, match="LLM_API_KEY"):
        build_provider(Settings(_env_file=None))


def test_smoke_script_is_not_part_of_any_suite():
    root = Path(__file__).resolve().parents[2]
    assert (root / "scripts" / "smoke-llm.sh").is_file()
    assert not list((root / "tests").rglob("*smoke_llm*"))
