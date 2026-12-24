"""Deterministic script detection (LLD 06 §3.1)."""

import unicodedata
from collections import Counter

from app.core.enums import Script

_MAJORITY = 0.6


def _script_of(char: str) -> Script | None:
    if not unicodedata.category(char).startswith("L"):
        return None
    code = ord(char)
    if 0x0900 <= code <= 0x097F:
        return Script.DEVANAGARI
    if 0x0B80 <= code <= 0x0BFF:
        return Script.TAMIL
    if code <= 0x00FF:  # A-Z, a-z and Latin-1 letters
        return Script.LATIN
    return None


def _letters(text: str) -> Counter[Script]:
    return Counter(s for c in unicodedata.normalize("NFC", text) if (s := _script_of(c)))


def detect_script(text: str) -> Script:
    counts = _letters(text)
    total = sum(counts.values())
    if not total:
        return Script.NONE
    script, count = counts.most_common(1)[0]
    return script if count / total >= _MAJORITY else Script.MIXED


def majority_script(text: str) -> Script:
    """The script with the most letters, used when ``detect_script`` says MIXED. A tie goes to the
    Indian script: a customer who types in it can read it."""
    counts = _letters(text)
    if not counts:
        return Script.NONE
    return max(counts, key=lambda s: (counts[s], s is not Script.LATIN))
