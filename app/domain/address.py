"""Address parsing without an LLM (LLD 07 §3.2). Pure apart from loading its word lists.

The same span finder serves the parser and the PII masker (LLD 06 §3.4), so whatever the parser
reads as an address is also what the masker hides, except for a short list of plain words.
"""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict

from app.core.enums import Language
from app.domain.pincode import normalise_digits, pincode_format

__all__ = [
    "AddressDraft",
    "AddressParse",
    "AddressProposal",
    "Span",
    "KNOWN_CITIES",
    "detect_spans",
    "format_address",
    "normalise_digits",
    "parse_address",
    "shows_a_place",
]

_DATA = Path(__file__).parent / "data"

SpanKind = Literal["pincode", "pin_candidate", "landmark", "line1", "city"]
Field3 = Literal["line1", "landmark", "pincode"]


class AddressDraft(BaseModel):
    model_config = ConfigDict(frozen=True)

    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None  # only ever a well-formed pincode
    city: str | None = None  # set only if the customer named one (T20)
    pincode_status: Literal["unchecked", "serviceable", "not_serviceable"] = "unchecked"


class AddressProposal(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["address"] = "address"
    line1: str
    landmark: str
    city: str
    pincode: str


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: SpanKind


@dataclass(frozen=True)
class AddressParse:
    draft: AddressDraft  # merged with the previous draft
    added: frozenset[str]  # fields this message supplied
    pincode_candidate: str | None  # digits as typed, normalised
    pincode_format: Literal["ok", "too_short", "too_long", "leading_zero", "none"]
    missing: tuple[Field3, ...]


# ---------------------------------------------------------------------------------------- word lists


def _nfc(value: str) -> str:
    return unicodedata.normalize("NFC", value)


def _load_yaml(name: str) -> dict[str, list[str]]:
    raw = yaml.safe_load((_DATA / name).read_text(encoding="utf-8"))
    return {key: [_nfc(str(item)).casefold() for item in items] for key, items in raw.items()}


_MARKERS = _load_yaml("landmark_markers.yaml")
_WORDS = _load_yaml("address_keywords.yaml")
_HOUSE_UNITS = {word: kind for kind, words in _load_yaml("house_units.yaml").items() for word in words}
KNOWN_CITIES = frozenset(
    _nfc(line.strip())
    for line in (_DATA / "known_cities.txt").read_text(encoding="utf-8").splitlines()
    if line.strip() and not line.startswith("#")
)

# Python's \b breaks inside Indian words, so word edges are spelled out: \w does not include vowel signs.
# Devanagari without its full stops, then Bengali to Malayalam.
_WORD = r"\w\u0900-\u0963\u0971-\u097F\u0980-\u0D7F"
_START, _END = rf"(?<![{_WORD}])", rf"(?![{_WORD}])"


def _alternation(phrases: list[str]) -> str:
    ordered = sorted(set(phrases), key=len, reverse=True)
    return "|".join(r"\s+".join(map(re.escape, phrase.split())) for phrase in ordered)


def _phrases(phrases: list[str]) -> re.Pattern[str]:
    return re.compile(rf"{_START}(?:{_alternation(phrases)}){_END}", re.IGNORECASE)


_CHATTER = frozenset(_WORDS["chatter"])
_LANDMARK_STOP = _CHATTER - frozenset(_WORDS["in_place_names"])
_LINKERS = frozenset(_WORDS["linkers"])
_KEYWORD = re.compile(
    rf"{_START}(?:(?:{_alternation(_WORDS['keywords'])}){_END}"
    rf"|(?:{_alternation(_WORDS['before_a_number'])})(?=[ \t]*\d))",
    re.IGNORECASE,
)
_LANDMARK_NOUNS = frozenset(_WORDS["landmark_nouns"])
# What ends a sentence, or a label such as "Here is the full one:".
_SENTENCE_END = ".।!?"
_LEAD_IN = re.compile(rf"(?:{_alternation(_WORDS['lead_ins'])}){_END}", re.IGNORECASE)
_PREPOSITION = _phrases(_MARKERS["preposition"])
_POSTPOSITION = _phrases(_MARKERS["postposition"])

_PIN_WORD = r"(?:pin\s*code|pincode|pin|पिन\s*कोड|पिन|பின்\s*கோடு|பின்)"
_PIN_NUMBER = r"(?:\d{3}[ \-]\d{3}(?!\d)|(?:\d ){5}\d(?!\d)|\d+)"
_MARKED_PIN = re.compile(
    rf"{_START}{_PIN_WORD}{_END}\s*(?:(?:is|hai|no\.?|है){_END}\s*)?[:\-–=]?\s*(?P<pin>{_PIN_NUMBER})",
    re.IGNORECASE,
)
_SIX = re.compile(r"(?<![\d/])(?<!\d[\-.])(?:\d{6}|\d{3} \d{3})(?![\d/])")
_FIVE_OR_SEVEN = re.compile(r"(?<![\d/\-])(?:\d{5}|\d{7})(?![\d/\-])")
_AFTER_ATTEMPT = re.compile(rf"(?:\s|[^\w\s]|(?:hai|h|है|தான்|bhaiya){_END})*$", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\d)(?:\+?91[ \-]?|0)?[6-9]\d{4}[ \-]?\d{5}(?!\d)")
_DATE_OR_TIME = re.compile(
    r"\d{1,2}\s*(?:(?:st|nd|rd|th)\s+(?=(?:jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec)|"
    r"morning|evening|afternoon)|(?:baje|बजे|மணி|am|pm|a\.m\.|p\.m\.|tarikh|tareekh|तारीख|தேதி|days?|din)"
    rf"{_END}|:\d\d|(?:jan|feb|mar|apr|june?|july?|aug|sep|oct|nov|dec)[a-z]*{_END})"
    rf"|{_START}(?:on|the)\s+\d{{1,2}}(?:st|nd|rd|th){_END}",
    re.IGNORECASE,
)
# "ke saamne wali gali": the words after the marker still describe the landmark.
_WALI = re.compile(rf"\s+(?:wali|wala|wale|वाली|वाला|वाले){_END}(?:\s+[{_WORD}]+)?", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\[[a-z ]+\]")
# A full stop ends a segment, except after the short forms used inside addresses.
_DELIMITER = re.compile(
    r"[,;\n|।?!:]|(?<!\bno)(?<!\bopp)(?<!\bst)(?<!\brd)(?<!\bh)(?<!\bapt)(?<!\bsec)(?<!\bdr)"
    r"(?<!\bfl)\.(?=\s|$)|\s[\-–](?=\s)",
    re.IGNORECASE,
)
_TOKEN = re.compile(rf"(?:[{_WORD}]|['’/#\-.](?=[{_WORD}])|(?<=h)\.|(?<=no)\.)+")

_MAX_LANDMARK_TOKENS = 6
# "Landmark would be the Ganesh temple": words between a marker and the landmark.
_AFTER_MARKER_SKIP = frozenset({"is", "the", "hai", "है", "of", "a", "would", "will", "be"})


def _is_chatter(token: str) -> bool:
    return token.casefold().strip(".") in _CHATTER


def _ends_landmark(token: str) -> bool:
    return token.casefold().strip(".") in _LANDMARK_STOP


def _tokens(text: str, start: int, end: int) -> list[re.Match[str]]:
    return list(_TOKEN.finditer(text, start, end))


def _cut(text: str, start: int, end: int) -> str:
    """Overwrite a consumed span with delimiters, keeping every offset."""
    return text[:start] + "\n" * (end - start) + text[end:]


def _segments(text: str) -> list[tuple[int, int]]:
    edges = [0]
    for match in _DELIMITER.finditer(text):
        edges += [match.start(), match.end()]
    edges.append(len(text))
    return [(a, b) for a, b in zip(edges[::2], edges[1::2], strict=True) if b > a]


# ------------------------------------------------------------------------------------------- finders


def _find_pincode(text: str) -> tuple[Span, str] | None:
    """The span to remove (marker included) and the digits."""
    marked = list(_MARKED_PIN.finditer(text))
    if marked:
        last = marked[-1]
        return Span(last.start(), last.end(), "pincode"), re.sub(r"\D", "", last["pin"])
    masked = _PHONE.sub(lambda m: " " * len(m[0]), text)
    found = list(_SIX.finditer(masked))
    if not found:  # an attempted pincode: 5 or 7 digits with nothing of substance after it
        found = [m for m in _FIVE_OR_SEVEN.finditer(masked) if _AFTER_ATTEMPT.match(masked, m.end())]
    if not found:
        return None
    last = found[-1]
    return Span(last.start(), last.end(), "pin_candidate"), re.sub(r"\D", "", last[0])


def _after_marker(text: str, marker_end: int, limit: int) -> tuple[int, int] | None:
    """The landmark that follows a preposition: up to a delimiter or the first word of talk."""
    gap = re.compile(r"[ \t]*[:\-–]?[ \t]*").match(text, marker_end)
    start = gap.end() if gap else marker_end
    stop = _DELIMITER.search(text, start, limit)
    taken: list[re.Match[str]] = []
    for token in _tokens(text, start, stop.start() if stop else limit):
        if not taken and token[0].casefold() in _AFTER_MARKER_SKIP:
            continue
        if taken and _ends_landmark(token[0]) and token[0].casefold() not in _LINKERS:
            break
        if not taken and _ends_landmark(token[0]):
            return None
        taken.append(token)
        if len(taken) == _MAX_LANDMARK_TOKENS:
            break
    return (taken[0].start(), taken[-1].end()) if taken else None


def _before_marker(text: str, marker_start: int) -> tuple[int, int] | None:
    """The landmark that precedes a postposition: back to a delimiter or a word of talk."""
    seg_start = 0
    for match in _DELIMITER.finditer(text, 0, marker_start):
        seg_start = match.end()
    tokens = _tokens(text, seg_start, marker_start)
    # A segment with a house number in it is a whole address run together: stop at its last part.
    run_on = any(any(c.isdigit() for c in t[0]) for t in tokens)
    taken: list[re.Match[str]] = []
    for index in range(len(tokens) - 1, -1, -1):
        token, word = tokens[index], tokens[index][0]
        if _ends_landmark(word):
            joins = taken and index and word.casefold() in _LINKERS and not _is_chatter(tokens[index - 1][0])
            if not joins:
                break
        if taken and run_on and (any(c.isdigit() for c in word) or _KEYWORD.fullmatch(word)):
            break
        taken.append(token)
        if len(taken) == _MAX_LANDMARK_TOKENS:
            break
    return (taken[-1].start(), taken[0].end()) if taken else None


def _find_landmark(text: str) -> tuple[Span, Span] | None:
    """``(value, consumed)``: the landmark itself, and it together with its marker. Last one wins."""
    found: tuple[Span, Span] | None = None
    for match in _POSTPOSITION.finditer(text):
        value = _before_marker(text, match.start())
        if value:
            tail = _WALI.match(text, match.end())
            consumed_to = tail.end() if tail else match.end()
            found = Span(*value, "landmark"), Span(value[0], consumed_to, "landmark")
    for match in _PREPOSITION.finditer(text):
        value = _after_marker(text, match.end(), len(text))
        consumed_from = match.start()
        if value is None:  # "Hanuman mandir landmark hai"
            if match[0].casefold() not in {"landmark", "लैंडमार्क", "அடையாளம்"}:
                continue
            value = _before_marker(text, match.start())
            if value is None:
                continue
            consumed_from = value[0]
        if found and found[1].start <= match.start() < found[1].end:
            continue
        found = (
            Span(*value, "landmark"),
            Span(min(consumed_from, value[0]), max(match.end(), value[1]), "landmark"),
        )
    return found


def _find_cities(text: str, known_cities: frozenset[str]) -> list[Span]:
    """A segment that is nothing but a known city, or "city: X"."""
    cities = {c.casefold() for c in known_cities}
    spans = []
    for start, end in _segments(text):
        tokens = [t for t in _tokens(text, start, end) if not t[0].isdigit()]
        while tokens and _is_chatter(tokens[0][0]):
            tokens.pop(0)
        while tokens and _is_chatter(tokens[-1][0]):
            tokens.pop()
        if tokens and " ".join(t[0] for t in tokens).casefold() in cities:
            spans.append(Span(tokens[0].start(), tokens[-1].end(), "city"))
    for match in re.finditer(r"(?<![\w])city\s*[:\-]\s*([^,;.\n\d]+)", text, re.IGNORECASE):
        spans.append(Span(match.start(1), match.start(1) + len(match[1].rstrip()), "city"))
    return spans


# "B-17", "14/2", "3B": a short number written the way house numbers are.
_HOUSE_SHAPE = re.compile(r"(?:[a-z]{1,2}[\-/]\d{1,4}|\d{1,4}(?:[/\-]\w{1,4})+|\d{1,4}[a-z]?)", re.IGNORECASE)
_UNITS = re.compile(r"\d+\s*%|₹\s*\d+|\brs\.?\s*\d+", re.IGNORECASE)


def _has_house_number(body: str, words: list[str]) -> bool:
    """A number that is part of an address, not a count, a price, a date or a time."""
    cleaned = _UNITS.sub(" ", _DATE_OR_TIME.sub(" ", body))
    numbers = [w for w in words if _HOUSE_SHAPE.fullmatch(w) and w in cleaned]
    if not numbers:
        return False
    if any(not w.isdigit() for w in numbers) or len(words) == 1:
        return True
    # "14 Shanti Kunj": a leading number followed by a name, not "2 parcels came late".
    return words[0] in numbers and not words[1][:1].islower()


def _line_segment(text: str, start: int, end: int) -> tuple[int, int, bool] | None:
    """Trim talk off a segment. ``(start, end, reads_like_an_address)``, or None to drop it."""
    lead = start + len(text[start:end]) - len(text[start:end].lstrip())
    while match := _LEAD_IN.match(text, lead, end):
        rest = text[match.end() : end]
        lead = match.end() + len(rest) - len(rest.lstrip(" \t:-–"))
    tokens = _tokens(text, lead, end)

    def keyword_at(index: int) -> bool:
        word = tokens[index][0]
        following = tokens[index + 1][0] if index + 1 < len(tokens) else ""
        preceding = tokens[index - 1][0] if index else ""
        if _KEYWORD.fullmatch(word):
            return True
        if len(word) == 1 and word.isalpha() and _KEYWORD.fullmatch(preceding):  # "Block A"
            return True
        numbering = ("no", "number")  # "Shop no 5": the "no" is not talk
        if (word.casefold() in numbering and preceding.casefold() in _HOUSE_UNITS) or (
            following.casefold().strip(".") in numbering and word.casefold() in _HOUSE_UNITS
        ):
            return True
        if word.casefold().strip(".") == "no" and index + 1 < len(
            tokens
        ):  # "No 7, Palm Grove": the house number
            number = tokens[index + 1]
            if _HOUSE_SHAPE.fullmatch(number[0]) and any(c.isdigit() for c in number[0]):
                return not _DATE_OR_TIME.match(text, number.start(), end)
        pair = f"{word} {following}".strip(), f"{preceding} {word}".strip()
        return any(_KEYWORD.fullmatch(p) for p in pair)

    while tokens and _is_chatter(tokens[0][0]) and not keyword_at(0):
        tokens.pop(0)
    # "kindly update it to 301 Maple Residency": cut the talk in front of where the address starts.
    anchor = next(
        (i for i, t in enumerate(tokens) if keyword_at(i) or any(c.isdigit() for c in t[0])),
        0,
    )
    if any(_is_chatter(t[0]) for t in tokens[:anchor]):
        del tokens[:anchor]
    while tokens and _is_chatter(tokens[-1][0]) and not keyword_at(len(tokens) - 1):
        tokens.pop()
    if not tokens:
        return None
    a, b = tokens[0].start(), tokens[-1].end()
    body = text[a:b]
    words = [t[0] for t in tokens]
    has_talk = any(_is_chatter(w) and not keyword_at(i) for i, w in enumerate(words))
    keyword = bool(_KEYWORD.search(body))
    has_digit = any(c.isdigit() for c in _UNITS.sub(" ", _DATE_OR_TIME.sub(" ", body)))
    address_like = (keyword and (has_digit or not has_talk)) or (
        not has_talk and _has_house_number(body, words)
    )
    if not address_like and (has_talk or all(_is_chatter(w) for w in words)):
        return None
    return a, b, address_like


# "Flat 9", "House no 14", "Sector 21", "Block B": a number with the word that says what it counts. Not
# "2nd Cross", which is a name. Customers write this text, so no repeat may stand inside another without a
# separator between them: a long message would take for ever.
_NUMBERED = re.compile(
    rf"(?P<word>{_alternation([*_WORDS['keywords'], *_WORDS['before_a_number'], *_HOUSE_UNITS])}){_END}"
    rf"[ .]{{0,3}}(?:(?:no|number|नंबर|எண்){_END}[ .]{{0,3}})?[:#\-]?[ ]{{0,3}}(?!\d+(?:st|nd|rd|th){_END})"
    rf"(?:(?:[a-z]{{1,2}}[/\-]?)?\d[a-z0-9]{{0,7}}(?:[/\-][a-z0-9]{{1,4}})*|[a-z]){_END}",
    re.IGNORECASE,
)
_LETTER_NUMBER = re.compile(r"[a-z]{1,2}[/\-]\d{1,4}", re.IGNORECASE)  # "C-204", but not "28/12"


def _is_house_number(body: str) -> bool:
    """The whole text is one house number: "Flat 9", "C-204". Not a bare number, which can mean anything."""
    match = _NUMBERED.fullmatch(body)
    return bool(match and _unit_of(match) in _HOUSE_UNITS.values()) or bool(_LETTER_NUMBER.fullmatch(body))


def _unit_of(match: re.Match[str]) -> str:
    word = " ".join(match["word"].casefold().split())
    return _HOUSE_UNITS.get(word, word)


def _is_lead_in(text: str, start: int, end: int) -> bool:
    """A sentence or a label in front of the address: "The address was wrong.", "New one:"."""
    body, mark = text[start:end], text[end : end + 1]
    if not mark or any(c.isdigit() for c in body):
        return False
    if mark == ":":
        return not _KEYWORD.search(body)
    return mark in _SENTENCE_END and sum(map(_is_chatter, body.split())) >= 2


def _find_line1(text: str) -> list[Span]:
    """The segments that make up line 1, or nothing if none of them reads like an address."""
    text = _PHONE.sub(lambda m: "\n" * len(m[0]), text)
    segments = _segments(text)
    kept = [s for start, end in segments if (s := _line_segment(text, start, end))]
    numbered = (a for a, b, _ in kept if any(c.isdigit() for c in text[a:b]))
    first = next(numbered, next((start for start, _, address_like in kept if address_like), None))
    if first is not None:
        lead_ins = [(a, b) for a, b in segments if b <= first and _is_lead_in(text, a, b)]
        kept = [s for s in kept if not any(a <= s[0] < b for a, b in lead_ins)]
        # "amar thikana bhul chilo, notun thikana: Flat 3A": talk before a label that ends in a colon
        labels = [a for a, b in lead_ins if text[b : b + 1] == ":"]
        if labels:
            kept = [s for s in kept if s[0] > labels[-1]]
    if not any(address_like for _, _, address_like in kept):
        return []
    body = "".join(text[a:b] for a, b, _ in kept)
    # "I moved to my new house yesterday": a sentence that names no place is not line 1
    talk = not any(c.isdigit() for c in body) and sum(map(_is_chatter, text.split())) >= 2
    if talk and not shows_a_place(text):
        return []
    if len(kept) == 1 and _is_house_number(body):
        return [Span(kept[0][0], kept[0][1], "line1")]
    if sum(c.isalnum() or unicodedata.category(c).startswith("M") for c in body) < 6:
        return []
    return [Span(a, b, "line1") for a, b, _ in kept]


def detect_spans(raw: str, *, known_cities: frozenset[str] = KNOWN_CITIES) -> list[Span]:
    """Address parts of ``raw``, which must be NFC. Offsets refer to ``raw``; spans do not overlap."""
    text = normalise_digits(raw)
    text = _PLACEHOLDER.sub(lambda m: "\n" * len(m[0]), text)
    spans: list[Span] = []
    if pin := _find_pincode(text):
        spans.append(pin[0])
        text = _cut(text, pin[0].start, pin[0].end)
    if landmark := _find_landmark(text):
        value, consumed = landmark
        spans.append(value)
        text = _cut(text, consumed.start, consumed.end)
    for city in _find_cities(text, known_cities):
        spans.append(city)
        text = _cut(text, city.start, city.end)
    spans += _find_line1(text)
    return sorted(spans, key=lambda s: s.start)


# ------------------------------------------------------------------------------------------- masking
#
# The span finder above errs towards reading words as an address, which suits the address flow. The
# masker must hide an address, and must not hide a sentence such as "the house was locked". So it asks
# first whether the message shows any sign of a place at all. A message with one is masked as before.

# Words for a home, or ordinary words that also occur in addresses: alone they are not a sign of a place.
_WEAK = frozenset(_WORDS["weak_keywords"]) | frozenset(_HOUSE_UNITS)
_AREA_WORD = re.compile(
    rf"{_START}(?:{_alternation([w for w in _WORDS['keywords'] if w not in _WEAK])}){_END}", re.IGNORECASE
)
_WEAK_WORD = _phrases(sorted(_WEAK))
# Numbers that say when or how much. Only in a context that cannot be a house number: "on 30/12" and
# "30/12 evening" are dates, and "14/2, Koramangala" stays a house number.
_WHEN_WORDS = r"(?:morning|afternoon|evening|night|subah|dopahar|shaam|ko|को|सुबह|दोपहर|शाम|காலை|மதியம்|மாலை)"
_WHEN_OR_MONEY = re.compile(
    rf"{_START}(?:on|date)\s+\d{{1,2}}/\d{{1,2}}(?![\w/\-])"
    rf"|(?<![\w/\-])\d{{1,2}}/\d{{1,2}}(?=\s+{_WHEN_WORDS}{_END})"
    rf"|{_START}(?:at|around|by|after|till|until)\s+\d{{1,2}}(?:[.:]\d\d)?(?![\w/\-])(?!\s*,\s*(?-i:[A-Z]))"
    rf"|\d{{1,2}}\s*(?:மணி|दिन|நாள்)[{_WORD}]*"
    rf"|\d+\s*(?:%|rupees?{_END}|rupaye{_END}|रुपये|रुपए|ரூபா[{_WORD}]*)"
    r"|(?<!\S)\d{1,2}[.)](?=\s)",  # "1. ... 2. ..." numbers a list
    re.IGNORECASE,
)


_HOME_WORDS = "|".join(sorted(map(re.escape, _HOUSE_UNITS), key=len, reverse=True))
_HOME_WORD = re.compile(
    rf"(?<![{_WORD}])(?:{_HOME_WORDS})(?![{_WORD}])",
    re.IGNORECASE,
)


def shows_a_place(text: str, plain: frozenset[str] = frozenset()) -> bool:
    """Whether ``text`` holds anything that only an address would: a street or area word, a numbered
    flat or house, a house number, a landmark, a pincode, or a short name with a word for a home.

    ``plain``: words that name no place, for a landmark such as "doctor ke paas".
    """
    text = _PLACEHOLDER.sub("\n", _nfc(normalise_digits(text)))
    text = _PHONE.sub("\n", text)
    if _MARKED_PIN.search(text) or _SIX.search(text):
        return True
    text = _DATE_OR_TIME.sub("\n", _WHEN_OR_MONEY.sub("\n", _UNITS.sub("\n", text)))
    if _AREA_WORD.search(text) or any(_unit_of(m) in _HOUSE_UNITS.values() for m in _NUMBERED.finditer(text)):
        return True
    # "my flat number is 21 not 12": a home and a number, with words between them
    if _HOME_WORD.search(text) and re.search(r"\d", text):
        return True
    if landmark := _find_landmark(text):
        value = landmark[0]
        words = {t[0].casefold() for t in _tokens(text, value.start, value.end)}
        if not words <= plain:
            return True
    for start, end in _segments(text):
        words = [t[0] for t in _tokens(text, start, end)]
        if any(_HOUSE_SHAPE.fullmatch(w) and not w.isdigit() for w in words):
            return True
        # "12, Hadapsar" and "14 Shanti Kunj", but not "2 parcels".
        for index, word in enumerate(words):
            following = words[index + 1] if index + 1 < len(words) else ""
            if word.isdigit() and (len(words) == 1 or following[:1].isupper()):
                return True
        body = text[start:end]
        if _WEAK_WORD.search(body) and len(words) <= 3:
            others = {w.casefold() for w in words if not _WEAK_WORD.fullmatch(w)}
            if others and not others & (plain | _CHATTER):
                return True
    return False


# -------------------------------------------------------------------------------------------- parser


def _value(text: str, start: int, end: int) -> str:
    return " ".join(text[start:end].split()).strip(" ,;:-–.।")


MAX_LINE1 = 300


@dataclass(frozen=True)
class _Part:
    text: str
    unit: str | None = None  # what its number counts: "flat", "sector"; "" for "C-204"; None without one

    @property
    def is_house(self) -> bool:
        return self.unit == "" or self.unit in _HOUSE_UNITS.values()


def _line_parts(line: str) -> list[_Part]:
    """Line 1 split at commas and after each number that has its own word."""
    parts: list[_Part] = []
    for piece in line.split(","):
        rest = piece.strip()
        while rest:
            head, unit = rest, None
            if match := _NUMBERED.match(rest):
                head, unit = match[0], _unit_of(match)
            elif _HOUSE_SHAPE.fullmatch(word := rest.split()[0]) and any(c.isdigit() for c in word):
                head, unit = word, ""
            parts.append(_Part(head, unit))
            rest = rest[len(head) :].strip(" -–.")
    return parts


def _merge_line1(previous: str | None, added: str) -> str:
    """Line 1 when it comes in several messages. Nothing the customer sent is dropped, except a number
    they correct and an old address that a whole new one replaces."""
    if not previous:
        return added
    old, new = _line_parts(previous), _line_parts(added)
    if all(any(p.is_house for p in parts) and any(not p.is_house for p in parts) for parts in (old, new)):
        return added  # a house number and a street or area: a whole address again
    texts = {p.text.casefold() for p in new}
    units = {p.unit for p in new if p.unit is not None}
    kept = [p for p in old if p.text.casefold() not in texts and p.unit not in units]
    houses = [p.text for parts in (new, kept) for p in parts if p.is_house]
    areas = [p.text for parts in (kept, new) for p in parts if not p.is_house]
    merged = ", ".join([*houses, *areas])
    return merged if len(merged) <= MAX_LINE1 else added


def parse_address(
    raw: str, previous: AddressDraft, *, known_cities: frozenset[str] = KNOWN_CITIES
) -> AddressParse:
    text = re.sub(r"[^\S\n]+", " ", normalise_digits(_nfc(raw))).strip()
    spans = detect_spans(text, known_cities=known_cities)
    supplied: dict[str, str | None] = {}

    candidate: str | None = None
    fmt: str = "none"
    if pin := _find_pincode(_PLACEHOLDER.sub(lambda m: "\n" * len(m[0]), text)):
        candidate, fmt = pincode_format(pin[1])
        # A bad pincode also clears the old one, so it is never confirmed by accident.
        supplied["pincode"] = candidate if fmt == "ok" else None

    for span in spans:
        if span.kind == "landmark":
            supplied["landmark"] = _value(text, span.start, span.end)
        elif span.kind == "city":
            supplied["city"] = _value(text, span.start, span.end)
    lines = [_value(text, s.start, s.end) for s in spans if s.kind == "line1"]
    if not spans and previous.line1 and previous.pincode and not previous.landmark:
        if landmark_answer := _short_landmark(text):  # the only thing we asked for
            supplied["landmark"] = landmark_answer
    if lines:
        supplied["line1"] = _merge_line1(previous.line1, ", ".join(line for line in lines if line))

    changes: dict[str, str | None] = dict(supplied)
    if "pincode" in supplied:
        changes["pincode_status"] = "unchecked"
    draft = previous.model_copy(update=changes)
    return AddressParse(
        draft=draft,
        added=frozenset(name for name, value in supplied.items() if value),
        pincode_candidate=candidate,
        pincode_format=fmt,  # type: ignore[arg-type]
        missing=tuple(f for f in ("line1", "landmark", "pincode") if not getattr(draft, f)),
    )


def _short_landmark(text: str) -> str | None:
    """A reply that is nothing but the name of a place: "Metro Station"."""
    words = [t[0] for t in _tokens(text, 0, len(text))]
    if not 1 <= len(words) <= _MAX_LANDMARK_TOKENS or any(map(_is_chatter, words)):
        return None
    if not any(word.casefold() in _LANDMARK_NOUNS for word in words):
        return None
    return _value(text, 0, len(text))


_LANDMARK_LABEL = {
    Language.EN: "Landmark",
    Language.HINGLISH: "Landmark",
    Language.HI: "लैंडमार्क",
    Language.TA: "அடையாளம்",
}


_UNIT = re.compile(
    r"^(?:flat|house|h|door|plot|room|shop|apt|apartment|unit)\b\.?\s*(?:no\b\.?)?\s*\w?$", re.IGNORECASE
)


def address_hint(line1: str, city: str, pincode: str) -> str:
    """The address without the house or flat number: it may be shown to a stranger (SD-59).

    Any part of ``line1`` that holds a digit is left out, so a number can never slip through.
    """
    parts = [part.strip() for part in line1.split(",")]
    kept = [p for p in parts if p and not any(c.isdigit() for c in p) and not _UNIT.match(p)]
    return ", ".join([*kept, " ".join(filter(None, (city.strip(), pincode.strip())))]).strip(", ")


def format_address(p: AddressProposal, language: Language) -> str:
    """The confirm-back text: ``line1, Landmark: x, city – pincode``."""
    return f"{p.line1}, {_LANDMARK_LABEL[language]}: {p.landmark}, {p.city} – {p.pincode}"
