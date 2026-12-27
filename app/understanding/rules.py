"""Code rules that run before, or instead of, the LLM (LLD 06 §3.2 and §3.3)."""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.enums import Flow, Language, Script, State
from app.core.errors import ConfigError
from app.domain.address import shows_a_place
from app.understanding.script import majority_script

LEXICON_DIR = Path(__file__).parent / "lexicons"


# ------------------------------------------------------------------------------------------- results


@dataclass(frozen=True)
class Stop:
    pass


@dataclass(frozen=True)
class CallbackRequest:
    """ "Don't message me, call me": goes to the desk, and is not an opt-out (SD-34)."""


@dataclass(frozen=True)
class Abuse:
    lexicon_hit: str  # the lexicon the phrase came from, such as "abuse.ta". Never customer text.


@dataclass(frozen=True)
class Yes:
    pass


@dataclass(frozen=True)
class No:
    pass


@dataclass(frozen=True)
class Cancel:
    pass


@dataclass(frozen=True)
class Discount:
    pass


@dataclass(frozen=True)
class AddressOk:
    pass


@dataclass(frozen=True)
class AddressText:
    pass


@dataclass(frozen=True)
class NeedsLLM:
    pass


RuleResult = (
    Stop | CallbackRequest | Abuse | Yes | No | Cancel | Discount | AddressOk | AddressText | NeedsLLM
)


# ------------------------------------------------------------------------------------------ lexicons

_LANGS = ("en", "hinglish", "hi", "ta")
_NAMES = (
    "yes",
    "yes_filler",
    "no",
    "cancel",
    "discount",
    "address_ok",
    "abuse",
    "stop",
    "stop_filler",
    "callback",
    "callback_filler",
)
Phrase = tuple[str, ...]


def tokens(text: str) -> Phrase:
    """Split on whitespace and punctuation or symbols, after NFC and casefolding. Not ``\\b``: it breaks
    inside Devanagari and Tamil words."""
    folded = unicodedata.normalize("NFC", text).casefold()
    spaced = "".join(
        " " if unicodedata.category(c)[0] in "PSZ" else c for c in folded if c not in "\u200c\u200d\ufe0f"
    )
    return tuple(spaced.split())


@dataclass(frozen=True)
class Lexicons:
    phrases: dict[str, dict[Phrase, str]]  # lexicon name -> phrase -> the file it came from

    @classmethod
    def load(cls, directory: Path = LEXICON_DIR) -> "Lexicons":
        """Raises ConfigError on a missing or empty file, so start-up fails visibly."""
        loaded: dict[str, dict[Phrase, str]] = {}
        files = [(name, lang) for name in _NAMES for lang in _LANGS]
        files += [("hinglish", "hinglish"), ("yes", "other")]
        for name, lang in files:
            path = directory / f"{name}.{lang}.txt"
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except OSError:
                raise ConfigError(f"lexicon file {path.name} is missing") from None
            found = [t for line in lines if not line.startswith("#") and (t := tokens(line))]
            if not found:
                raise ConfigError(f"lexicon file {path.name} is empty")
            for phrase in found:
                loaded.setdefault(name, {})[phrase] = f"{name}.{lang}"
        return cls(loaded)


def _find(words: Phrase, lexicon: dict[Phrase, str]) -> str | None:
    """The source of the first phrase that occurs in ``words`` as a token sequence."""
    for phrase, source in lexicon.items():
        size = len(phrase)
        if any(words[i : i + size] == phrase for i in range(len(words) - size + 1)):
            return source
    return None


def _cover(words: Phrase, *lexicons: dict[Phrase, str]) -> list[int] | None:
    """Split ``words`` wholly into phrases, longest first. The index of the lexicon of each, or None."""
    longest = max(len(p) for lexicon in lexicons for p in lexicon)
    used: list[int] = []
    position = 0
    while position < len(words):
        for size in range(min(longest, len(words) - position), 0, -1):
            chunk = words[position : position + size]
            index = next((i for i, lexicon in enumerate(lexicons) if chunk in lexicon), None)
            if index is not None:
                used.append(index)
                position += size
                break
        else:
            return None
    return used


# --------------------------------------------------------------------------------------------- rules

_EXACT_STOP = frozenset(unicodedata.normalize("NFC", w).casefold() for w in ("stop", "स्टॉप", "ஸ்டாப்"))
_MAX_COVER_TOKENS = 5
_CLAUSE = re.compile(r"[,.!?;।\n]+")
# Never read an address as confirmed when the message also says no.
_NEGATIONS = frozenset(
    unicodedata.normalize("NFC", w)
    for w in (
        "no",
        "not",
        "nahi",
        "nahin",
        "nai",
        "galat",
        "wrong",
        "नहीं",
        "नही",
        "गलत",
        "இல்லை",
        "இல்ல",
        "தவறு",
    )
)


def _is_trailing_noise(char: str) -> bool:
    """Whitespace, full stops, exclamation marks and emoji."""
    return char.isspace() or char in ".!।\u200d\ufe0f\u20e3" or unicodedata.category(char) in ("So", "Sk")


class Rules:
    def __init__(self, lexicons: Lexicons) -> None:
        self._lex = lexicons.phrases

    def is_exact_stop(self, text: str) -> bool:
        """The whole message is the word STOP. Also used by the STOP fast path (LLD 05 §3.6)."""
        word = unicodedata.normalize("NFC", text).strip()
        while word and _is_trailing_noise(word[-1]):
            word = word[:-1]
        return word.casefold() in _EXACT_STOP

    def _is_stop_phrase(self, words: Phrase) -> bool:
        """The whole message is nothing but opt-out phrases and politeness (DEV-005).

        Anything else in it ("don't stop messaging", "bus stop ke paas", "... call karo") means no match.
        """
        used = _cover(words, self._lex["stop"], self._lex["stop_filler"]) if words else None
        return used is not None and 0 in used

    def _has_stop_clause(self, text: str) -> bool:
        """One part of the message is an opt-out by itself: "enough of this, STOP"."""
        clauses = (c for c in _CLAUSE.split(text) if c.strip())
        return any(self.is_exact_stop(c) or self._is_stop_phrase(tokens(c)) for c in clauses)

    def has_yes(self, text: str) -> bool:
        """A word that says yes is somewhere in the message (LLD 05 §3.8: no write on a doubtful yes)."""
        return _find(tokens(text), self._lex["yes"]) is not None

    def _confirms_address(self, text: str, words: Phrase) -> bool:
        """A yes with the usual words around it: "haan ye sahi hai". Never a question."""
        if not 1 <= len(words) <= _MAX_COVER_TOKENS or "?" in text:
            return False
        used = _cover(words, self._lex["yes"], self._lex["yes_filler"])
        return used is not None and 0 in used

    def _is_callback_request(self, words: Phrase) -> bool:
        """The whole message is "no messages" plus "call me" (SD-34).

        Matching the whole message keeps "don't message or call me" out.
        """
        lex = self._lex
        names = ("stop", "callback", "stop_filler", "callback_filler")
        used = _cover(words, *(lex[name] for name in names)) if words else None
        return used is not None and 0 in used and 1 in used

    def _covers(self, words: Phrase, name: str) -> bool:
        return 1 <= len(words) <= _MAX_COVER_TOKENS and _cover(words, self._lex[name]) is not None

    def check(self, text: str, *, state: State, flow: Flow, language: Language | None) -> RuleResult:
        """``language`` is part of the designed interface; every lexicon is checked whatever it is,
        because customers switch languages."""
        words = tokens(text)
        if self.is_exact_stop(text):
            return Stop()
        if self._is_stop_phrase(words):  # in every flow: opting out must not depend on the model
            return Stop()
        if hit := _find(words, self._lex["abuse"]):
            return Abuse(hit)
        if self._is_callback_request(words):
            return CallbackRequest()
        if flow is Flow.ADDRESS:  # never NeedsLLM: address text must not reach the LLM
            # No model reads this flow, so an opt-out inside a longer message is looked for here, and
            # only when the message holds no part of an address ("bus stop ke paas").
            if self._has_stop_clause(text) and not shows_a_place(text):
                return Stop()
            if _find(words, self._lex["cancel"]):
                return Cancel()
            if _find(words, self._lex["discount"]):
                return Discount()
            if state is State.CONFIRMING:
                if self._confirms_address(text, words):
                    return Yes()
                if self._covers(words, "no"):
                    return No()
            if (
                _find(words, self._lex["address_ok"])
                and not _NEGATIONS.intersection(words)
                and not any(c.isdigit() for c in text)
            ):
                return AddressOk()
            return AddressText()
        if state is State.CONFIRMING:
            if self._covers(words, "yes"):
                return Yes()
            if self._covers(words, "no"):
                return No()
        return NeedsLLM()

    def hinglish_hint(self, text: str) -> bool:
        return _find(tokens(text), self._lex["hinglish"]) is not None


# ----------------------------------------------------------------------------------- reply language


class _HasLanguage(Protocol):
    """The part of ``Understanding`` (LLD 06 §1.4) that the language rule reads."""

    @property
    def language(self) -> Language: ...


_LATIN_LANGUAGES = (Language.EN, Language.HINGLISH)


def derive_language(
    script: Script, u: _HasLanguage | None, text: str, previous: Language | None, rules: Rules
) -> Language:
    """The reply follows the customer (SD-25), each language in its own script (SD-30)."""
    if script is Script.MIXED:
        script = majority_script(text)
    if script is Script.DEVANAGARI:
        return Language.HI
    if script is Script.TAMIL:
        return Language.TA
    if script is Script.NONE:
        return previous or Language.EN
    if u is not None and u.language in _LATIN_LANGUAGES:
        return u.language
    if rules.hinglish_hint(text):
        return Language.HINGLISH
    return previous if previous in _LATIN_LANGUAGES else Language.EN
