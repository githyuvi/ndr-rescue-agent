"""Reading the TMS values that say why a delivery failed and which language to open in (SD-58). Pure.

The TMS accepts any text for both. Only spelling differences are settled here. A reason code that is
still unknown is read by the LLM together with the courier remark (LLD 06 §3.8).
"""

import re
import unicodedata

from app.core.enums import Language, ReasonCode

_LANGUAGES = {
    Language.EN: ("en", "eng", "english", "अंग्रेज़ी", "ஆங்கிலம்"),
    Language.HI: ("hi", "hin", "hindi", "हिन्दी", "हिंदी"),
    Language.TA: ("ta", "tam", "tamil", "தமிழ்"),
    Language.HINGLISH: ("hinglish", "hi_latn", "hin_latn"),  # Hindi in Latin script
}
_REGION = re.compile(r"_(?:[a-z]{2}|[0-9]{3})$")  # en-IN, hi_IN, ta-LK


def _key(value: str) -> str:
    """Case, spaces and hyphens do not matter: "Address issue" is ADDRESS_ISSUE."""
    return re.sub(r"[\s\-_]+", "_", unicodedata.normalize("NFC", value).strip().casefold()).strip("_")


_REASONS = {_key(code.value): code for code in ReasonCode}
_NAMES = {_key(name): language for language, names in _LANGUAGES.items() for name in names}


def known_reason(raw: str) -> ReasonCode | None:
    """None for a code that is not one of ours, however clear its meaning is."""
    return _REASONS.get(_key(raw))


def reason_label(raw: str) -> str:
    """For the timeline, which takes codes only. The raw value can be any text, customer data included."""
    known = known_reason(raw)
    return known.value if known else "UNKNOWN"


def read_language(raw: str | None) -> Language | None:
    """One of our four languages, or None when the value is empty, unknown or gibberish."""
    key = _key(raw or "")
    return _NAMES.get(key) or _NAMES.get(_REGION.sub("", key))
