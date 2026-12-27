"""The model side of a run: the stand-in used without a network, and the guard around any provider.

``StandIn`` is NOT a model. It sees exactly what the real provider would see (the masked message and
its context, never a conversation id or a gold label) and classifies it with a small keyword list. The
list was written knowing the vocabulary of the sample set, so a pass through it shows that the
application does the right thing once a message is understood, not that messages get understood.

No gold action needs the intents ``wrong_number``, ``ask_why`` or ``other_request``, so the list has no
words for them. It cannot read a reason code either: an unfamiliar one is always UNKNOWN.
"""

import json
import re
import unicodedata
from typing import Any

from app.core.enums import ReasonReading
from app.llm.registry import DEEPSEEK_FLASH
from app.llm.types import ProviderError, ProviderResult
from app.understanding.masker import DAY_WORDS
from app.understanding.script import detect_script


def _has(text: str, words: str) -> bool:
    return re.search(unicodedata.normalize("NFC", words), text) is not None


_DAYS = (  # longest first: "day after tomorrow" contains "tomorrow"
    (2, r"day after tomorrow|\bparso|परसों|நாளை மறுநாள்"),
    (1, r"\btomorrow|\bkal\b|कल|நாளை"),
    (0, r"\btoday\b|\baaj\b|आज|இன்று"),
)
_SLOTS = (
    ("morning", r"morning|subah|सुबह|காலை"),
    ("afternoon", r"afternoon|dopahar|दोपहर|மதியம்"),
    ("evening", r"evening|shaam|शाम|மாலை"),
)
_INTENTS = (  # first match wins
    ("discount_or_refund", r"discount|refund|cashback|छूट|रिफंड|தள்ளுபடி"),
    ("off_topic", r"match|cricket|score|recommend|मैच|மேட்ச்"),
    ("not_ordered", r"never ordered|order hi nahi|ऑर्डर नहीं|ஆர்டர் செய்யவில்லை"),
    ("cancel_order", r"cancel|don'?t want|nahi chahiye|नहीं चाहिए|வேண்டாம்|रद्द|ரத்து"),
    ("accept_prepaid", r"online|\bupi\b|ऑनलाइन|ஆன்லைன"),
)


class StandIn:
    name = "stand-in"
    model = "keywords"
    spec = DEEPSEEK_FLASH  # its prompt and retry policy; a run without --live reports no cost

    def classify(self, message: str, language_hint: str | None) -> dict[str, Any]:
        text = unicodedata.normalize("NFC", message).casefold()
        script = detect_script(text).value
        if script == "devanagari":
            language = "hi"
        elif script == "tamil":
            language = "ta"
        elif _has(text, r"\b(hai|nahi|kya|karo|theek|haan|bhej|le|kal|parso|do)\b"):
            language = "hinglish"
        else:
            language = language_hint or "en"
        intent = next((name for name, words in _INTENTS if _has(text, words)), None)
        offset = next((n for n, words in _DAYS if _has(text, words)), None)
        slot = next((name for name, words in _SLOTS if _has(text, words)), None)
        if intent is None and (offset is not None or slot):
            intent = "schedule"
        timed = intent in ("schedule", "discount_or_refund")  # "today's match" books nothing
        return {
            "language": language,
            "intent": intent or "unclear",
            "day_kind": "relative" if timed and offset is not None else "none",
            "offset_days": offset if timed else None,
            "weekday": None,
            "cal_day": None,
            "cal_month": None,
            "slot": slot if timed else None,
            "clock_time": None,
            "refusal_reason": None,
            "confidence": 0.9 if intent else 0.3,
        }

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        asked = json.loads(user)
        if "reason_code" in asked:
            wire = {"reading": ReasonReading.UNKNOWN.value, "confidence": 1.0}
        else:
            wire = self.classify(asked["message"], asked["language_hint"])
        return ProviderResult(json.dumps(wire), self.model, 0, 0, 0, 0, None)


class NoModel:
    """Every call fails: what the code rules achieve with the model down."""

    name = "none"
    model = "none"
    spec = DEEPSEEK_FLASH

    async def complete_json(self, **_: Any) -> ProviderResult:
        raise ProviderError("transient")


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFC", text).casefold())


def _texts(asked: dict[str, Any]) -> list[str]:
    """Everything in a prompt that a customer, the agent or the courier wrote."""
    if "reason_code" in asked:
        return [asked["reason_code"], asked["courier_remark"] or ""]
    return [asked["message"], *(turn["text"] for turn in asked["recent_turns"])]


class Guarded:
    """Counts calls, caps them, and refuses to send a prompt that holds seeded customer data."""

    def __init__(self, inner: Any, *, max_calls: int | None = None) -> None:
        self.name, self.model, self.spec = inner.name, inner.model, inner.spec
        self._inner = inner
        self._max_calls = max_calls
        self._secrets: tuple[str, ...] = ()
        self._words: frozenset[str] = frozenset()
        self.calls = 0
        self.sent = 0  # calls that reached the inner provider
        self.leaks = 0

    def protect(self, values: list[str], words: list[str] = ()) -> None:
        """The customer data of the conversation now running. Short values would match by chance, and
        ``words`` (such as names) count only as whole words. A name word that is also a day or time word
        ("Morning", "Sunday", "மாலை") is left out: the masker keeps those readable on purpose, so the
        customer's own "morning" must reach the model (LLD 06 §3.4)."""
        self._words = frozenset(
            w.casefold()
            for w in words
            if len(w) >= 4 and unicodedata.normalize("NFC", w).casefold() not in DAY_WORDS
        )
        self._secrets = tuple(s for v in values if v and len(s := _squash(v)) >= 4)

    async def complete_json(self, *, system: str, user: str, schema: dict, timeout_s: float):
        self.calls += 1
        texts = _texts(json.loads(user))
        squashed = [_squash(t) for t in texts]
        if any(secret in text for secret in self._secrets for text in squashed) or any(
            word.strip(".,!?:;()'\"").casefold() in self._words for text in texts for word in text.split()
        ):
            self.leaks += 1
            raise ProviderError("refused")
        if self._max_calls is not None and self.sent >= self._max_calls:
            raise ProviderError("misconfigured")
        self.sent += 1
        return await self._inner.complete_json(system=system, user=user, schema=schema, timeout_s=timeout_s)
