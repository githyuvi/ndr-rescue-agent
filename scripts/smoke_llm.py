"""Real-API smoke test of the LLM gateway: synthetic, masked messages. Run scripts/smoke-llm.sh.

It costs money (a handful of calls), needs LLM_API_KEY, and is never run by the test suites. Nothing
is stored: the database and recorder are stand-ins that only collect the token counts. It prints the
synthetic input and the validated output, never a setting's value.
"""

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import load_settings  # noqa: E402
from app.core.clock import SystemClock  # noqa: E402
from app.core.deadline import Deadline  # noqa: E402
from app.core.errors import ConfigError  # noqa: E402
from app.core.records import ConversationRef  # noqa: E402
from app.understanding.gateway import LlmGateway, build_provider  # noqa: E402
from app.understanding.masker import KnownPII, Masker  # noqa: E402
from app.understanding.schema import GatewayError, Intent, UnderstandInput  # noqa: E402

# Made-up details: the phone, name and address belong to nobody.
FAKE = KnownPII(
    name_tokens=("Testname",), phone="9000000001", line1="12 Example Street", city="Pune", pincode="411001"
)

# (label, message, state, expecting, expected intent, expected slot, expected offset_days, language)
CASES = [
    ("en", "Hi, Testname here. Please deliver to 12 Example Street tomorrow evening",
     "OPENED", ("day", "slot"), Intent.SCHEDULE, "evening", 1, "en"),
    ("hinglish", "bhaiya parso subah bhej dena, mera number 9000000001 hai",
     "OPENED", ("day", "slot"), Intent.SCHEDULE, "morning", 2, "hinglish"),
    ("hi", "मैंने यह ऑर्डर किया ही नहीं था",
     "OPENED", ("reason",), Intent.NOT_ORDERED, None, None, "hi"),
    ("ta", "நாளைக்கு மதியம் டெலிவரி செய்யுங்கள்",
     "COLLECTING", ("day", "slot"), Intent.SCHEDULE, "afternoon", 1, "ta"),
    ("callback", "msg pe baat nahi ho payegi, aap mujhe ek baar ring kar lena",
     "OPENED", ("day", "slot"), Intent.CALLBACK_REQUEST, None, None, "hinglish"),
]  # fmt: skip


class Usage:
    """Stands in for the recorder: keeps the token counts in memory."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.errors: list[str] = []

    async def cost(self, tx, *, conversation_id, units, cost, latency_ms):
        self.calls.append({**units, "cost": cost, "latency_ms": latency_ms})

    async def timeline(self, tx, *, details=None, **ignored):
        if details and "code" in details:
            self.errors.append(details["code"])

    async def raise_alert(self, tx, kind, detail=None): ...

    async def clear_alert(self, tx, kind): ...


class NoDatabase:
    @asynccontextmanager
    async def tx(self):
        yield None


async def main() -> int:
    try:
        settings = load_settings()
        provider = build_provider(settings)
    except ConfigError as exc:
        print(f"not run: {exc.message}")
        return 2
    usage = Usage()
    clock = SystemClock()
    gateway = LlmGateway(provider, usage, NoDatabase(), clock, settings)
    conversation = ConversationRef("smoke", "smoke", "smoke", "smoke")
    print(f"provider={provider.name} model={provider.model}")
    valid = right = 0
    for label, text, state, expecting, intent, slot, offset, language in CASES:
        message, _ = Masker().mask(text, FAKE)
        inp = UnderstandInput(
            message=message, flow="reschedule", state=state, expecting=expecting, language_hint=None
        )
        before = len(usage.calls)
        out = await gateway.understand(inp, conversation=conversation, deadline=Deadline.after(clock, 20))
        print(f"\n[{label}] sent: {message}")
        if isinstance(out, GatewayError):
            print(f"  FAILED: {out.kind} {usage.errors}")
            if out.kind == "misconfigured":
                break  # the next call would fail the same way
        else:
            valid += 1
            day = out.schedule.day if out.schedule else None
            got_slot = out.schedule.slot if out.schedule else None
            ok = (out.intent, got_slot, getattr(day, "offset_days", None), out.language.value) == (
                intent, slot, offset, language,
            )  # fmt: skip
            right += ok
            print(f"  {'ok' if ok else 'DIFFERS'}: {out.model_dump_json(exclude_none=True)}")
        for call in usage.calls[before:]:
            print(
                f"  tokens in={call['input']} (cached {call['cache_hit']}) out={call['output']} "
                f"latency={call['latency_ms']} ms"
            )
    total = {k: sum(c[k] for c in usage.calls) for k in ("input", "cache_hit", "output")}
    print(f"\nvalid {valid}/{len(CASES)}, as expected {right}/{len(CASES)}, failed attempts {usage.errors}")
    print(f"billed calls {len(usage.calls)}, tokens {total}")
    low, high = (sum(getattr(c["cost"], end) for c in usage.calls) for end in ("low", "high"))
    print(f"cost USD {low} to {high}")
    return 0 if valid == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
