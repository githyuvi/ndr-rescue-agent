"""Checks a message body before it is stored or sent (LLD 09 §3.2, SD-24). Pure.

Reviewed templates skip the promise lexicon: "we can't offer a discount" would trip it (LLD 09 §3.2).
"""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

from app.core.enums import Language
from app.core.errors import ConfigError
from app.understanding.masker import PLACEHOLDERS

PROMISE_TERMS = Path(__file__).parent / "promise_terms.yaml"
MAX_CHARS = 2000

_LEFTOVER = re.compile("|".join([r"\{[A-Za-z0-9_]*\}", *map(re.escape, PLACEHOLDERS)]))
# zero-width characters and the Devanagari nukta: "मुफ़्त" and "मुफ्त" are one word
_DROP = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u00ad\u093c"))


@dataclass(frozen=True)
class Pass:
    pass


@dataclass(frozen=True)
class Block:
    reason: Literal["placeholder", "promise_term", "too_long"]
    term: str | None = None  # what matched, so the desk user can rephrase


def _fold(text: str) -> str:
    """NFKD splits nukta letters so the nukta can be dropped; NFC puts the rest back."""
    plain = unicodedata.normalize("NFKD", text).translate(_DROP)
    return " ".join(unicodedata.normalize("NFC", plain).casefold().split())


class Guardrail:
    def __init__(self, path: Path = PROMISE_TERMS) -> None:
        """``words`` match whole words, ``stems`` match anywhere (Indian words take endings),
        ``patterns`` are regular expressions."""
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            words = [r"(?<![a-z])" + re.escape(_fold(w)) + r"(?![a-z])" for w in data["words"]]
            stems = [re.escape(_fold(s)) for s in data["stems"]]
            patterns = list(data["patterns"])
        except (OSError, KeyError, TypeError, yaml.YAMLError):
            raise ConfigError("the promise term list is missing or invalid") from None
        self._promise = re.compile("|".join([*patterns, *words, *stems]))

    def promise_term(self, text: str) -> str | None:
        found = self._promise.search(_fold(text))
        return found[0] if found else None

    def check(
        self, body: str, language: Language | None, *, reviewed_template: bool, max_chars: int = MAX_CHARS
    ) -> Pass | Block:
        """The lexicon covers all 4 languages whatever ``language`` says: people mix them."""
        if leftover := _LEFTOVER.search(body):
            return Block("placeholder", leftover[0])
        if len(body) > max_chars:
            return Block("too_long")
        if not reviewed_template and (term := self.promise_term(body)):
            return Block("promise_term", term)
        return Pass()
