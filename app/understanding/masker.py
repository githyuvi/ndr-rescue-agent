"""PII masking. Only masked text reaches the LLM (I2, SD-05, LLD 06 §3.4)."""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.domain.address import KNOWN_CITIES, detect_spans, normalise_digits, shows_a_place
from app.understanding.names import sounds_like

_MASKER_TOKEN = object()

PLACEHOLDERS = (
    "[customer name]",
    "[phone number]",
    "[address]",
    "[pincode]",
    "[city]",
    "[landmark]",
    "[email]",
    "[number]",
)
PlaceholderMap = Mapping[str, tuple[str, ...]]  # placeholder -> originals; stays in the process


class MaskedText:
    """Text with PII replaced by placeholders. Only ``Masker`` can build one."""

    __slots__ = ("_value",)

    def __init__(self, value: str, *, _token: object) -> None:
        if _token is not _MASKER_TOKEN:
            raise TypeError("MaskedText is created only by Masker")
        self._value = value

    def __str__(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return f"MaskedText({self._value!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, MaskedText) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)


@dataclass(frozen=True)
class KnownPII:
    """What the context already knows. Kept out of ``repr`` so it cannot be logged by accident."""

    name_tokens: tuple[str, ...] = field(repr=False)
    phone: str = field(repr=False)
    line1: str = field(repr=False)
    city: str = field(repr=False)
    pincode: str = field(repr=False)
    draft_landmark: str | None = field(default=None, repr=False)
    draft_line1: str | None = field(default=None, repr=False)
    shown_address: str = field(default="", repr=False)  # as the general opener writes it (SD-59)


_WORD = r"\w\u0900-\u0963\u0971-\u097F\u0980-\u0D7F"
_START, _END = rf"(?<![{_WORD}])", rf"(?![{_WORD}])"

# Any Indian mobile: optional +91 or 0, then 10 digits, contiguous or written 5 + 5.
_ANY_PHONE = re.compile(r"(?<!\d)(?:(?:\+|00)?91[\s\-]*|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
# Digits in groups of any size, as people write a number they read out: "8100 000 494", "011 3527 5162".
_GROUPED_DIGITS = re.compile(r"(?<![\d\w])\+?\d(?:[\s\-.]?\d){7,13}(?![\d\w])")
_EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)*")  # also UPI ids
# PAN: five letters, of which the fourth names the holder type, four digits, a letter. GSTIN holds a PAN.
_PAN = re.compile(r"(?<![^\W_])[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z](?![^\W_])", re.IGNORECASE)
_GSTIN = re.compile(
    r"(?<![^\W_])\d{2}[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z][A-Z\d]Z[A-Z\d](?![^\W_])", re.IGNORECASE
)
_SIX_DIGITS = re.compile(r"(?<!\d)(?:\d{6}|\d{3} \d{3})(?!\d)")
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d{4}[ \-]){2,}\d{1,4}(?!\d)|\d{5,}")

# The address parser reads "no answer at door" and "road closed" as parts of an address, which would
# leave nothing of a courier remark. A phrase made only of these words names no place, so it stays.
# Never add a word that street names use, such as "station", "hub" or "main".
_PLAIN_WORDS = frozenset(
    "phone mobile switched off call calls called answer answered answering response reachable unreachable "
    "available unavailable busy ringing tried once twice times customer consignee nobody door house locked "
    "closed shut refused rejected parcel package shipment damaged broken torn lost stolen vehicle breakdown "
    "heavy rain road blocked flooded cash ready card swipe declined door last week month "
    "doctor rider time us डॉक्टर राइडर उस समय वक्त ताला बंद பூட்டி பூட்டியிருந்தது இருந்தது".split()
)

# Names that are also words for a day or a time. Alone they stay readable: "kal" is mostly tomorrow.
DAY_WORDS = frozenset(
    "kal aaj parso subah shaam dopahar morning evening afternoon night today tomorrow sunday monday "
    "tuesday wednesday thursday friday saturday कल आज सुबह शाम நாளை இன்று காலை மாலை".split()
)

# Who the writer is to the customer, not a name: the model must see it (SD-66).
_ROLE_WORDS = frozenset(
    "unka unki inka inki iska uska unke inke ka ki ke beta beti bhai behen bahan didi chacha mama pati patni "
    "wife husband son daughter brother sister padosi neighbour neighbor watchman guard maid driver "
    "उनका उनकी इनका इनकी इसका उसका का की बेटा बेटी भाई बहन पति पत्नी पड़ोसी चौकीदार".split()
)

_INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff]")

_NAME_WORD = rf"(?!(?:है|हूँ|हूं|hai|is|and|और){_END})[{_WORD}]+"
_NAME = rf"(?P<name>{_NAME_WORD}(?:[ \t]+{_NAME_WORD})?)"
_INTRODUCTIONS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"{_START}(?:my name is|my name's|mera naam|मेरा नाम|என் பெயர்|எனது பெயர்){_END}\s*[:\-]?\s*{_NAME}",
        rf"{_START}(?:main|mein|मैं){_END}\s+{_NAME}\s+(?:bol\s*rah[aie]|बोल\s*रह[ाीे])",
        rf"{_START}this is{_END}\s+{_NAME}\s+(?:speaking|here){_END}",
    )
)
# "It's Rita D'Souza here". The name must be capitalised, or "I am waiting here" would lose a word.
_HERE = re.compile(
    rf"{_START}(?i:it['’]?s|it is|i am|i['’]?m|this is){_END}\s+"
    rf"(?P<name>[A-Z][{_WORD}'’]*(?:[ \t]+[A-Z][{_WORD}'’]*)?)\s+(?i:here|speaking){_END}"
)


def _loose(value: str) -> str | None:
    """A pattern for ``value`` that ignores case, spacing and punctuation between its words."""
    words = re.findall(rf"[{_WORD}]+", unicodedata.normalize("NFC", value))
    if not words:
        return None
    return _START + r"[\s,.\-/#]*".join(map(re.escape, words)) + _END


def _is_phone(digits: str) -> bool:
    """A mobile: 10 digits from 6-9, or with 91 in front. A landline: 0, the STD code and the number."""
    return (
        (len(digits) == 10 and digits[0] in "6789")
        or (len(digits) == 12 and digits[:2] == "91" and digits[2] in "6789")
        or (len(digits) == 11 and digits[0] == "0")
    )


def _names_no_place(value: str) -> bool:
    return _PLAIN_WORDS.issuperset(re.findall(rf"[{_WORD}]+", value.casefold()))


class Masker:
    def mask(self, text: str, known: KnownPII) -> tuple[MaskedText, PlaceholderMap]:
        found: dict[str, list[str]] = {}
        # Digits are made ASCII first so that Devanagari and Tamil numbers cannot slip through.
        current = normalise_digits(unicodedata.normalize("NFC", text))

        def keep(placeholder: str, original: str) -> str:
            found.setdefault(placeholder, []).append(original)
            return placeholder

        def replace(pattern: re.Pattern[str] | str | None, placeholder: str) -> None:
            nonlocal current
            if pattern is None:
                return
            if isinstance(pattern, str):
                pattern = re.compile(pattern, re.IGNORECASE)
            current = pattern.sub(lambda m: keep(placeholder, m[0]), current)

        # 1. phone
        digits = re.sub(r"\D", "", known.phone)[-10:]
        if len(digits) == 10:
            replace(
                r"(?<!\d)(?:(?:\+|00)?91[\s\-.]*|0)?" + r"[\s\-.()]*".join(digits) + r"(?!\d)",
                "[phone number]",
            )
        replace(_ANY_PHONE, "[phone number]")
        current = _GROUPED_DIGITS.sub(
            lambda m: keep("[phone number]", m[0]) if _is_phone(re.sub(r"\D", "", m[0])) else m[0], current
        )
        # 2. email, PAN and GSTIN
        replace(_EMAIL, "[email]")
        replace(_GSTIN, "[number]")
        replace(_PAN, "[number]")
        # 3. address: the phrase the general opener showed (some of its parts are too short to be masked
        # alone), what we already hold, then what the parser finds, then other pincodes
        if known.shown_address:
            # The full address first: replacing its end would leave the house number behind.
            replace(_loose(f"{known.line1} {known.city} {known.pincode}"), "[address]")
            replace(_loose(known.shown_address), "[address]")
        lines = [line for line in (known.line1, known.draft_line1) if line]
        parts = [part for line in lines for part in line.split(",") if sum(c.isalnum() for c in part) >= 6]
        for value in sorted(lines + parts, key=len, reverse=True):
            replace(_loose(value), "[address]")
        # A landmark or pincode we already hold gets its own label, before the parser can claim it.
        if known.draft_landmark:
            replace(_loose(known.draft_landmark), "[landmark]")
        replace(_loose(known.pincode), "[pincode]")
        cities = KNOWN_CITIES | {known.city} if known.city else KNOWN_CITIES
        spans = detect_spans(current, known_cities=cities)
        if not shows_a_place(current, _PLAIN_WORDS):  # "I get home late": talk, not a line of an address
            spans = [span for span in spans if span.kind != "line1"]
        labels = {"city": "[city]", "pincode": "[pincode]", "pin_candidate": "[pincode]"}
        for span in reversed(spans):
            if _names_no_place(current[span.start : span.end]):
                continue
            label = labels.get(span.kind, "[address]")
            current = (
                current[: span.start] + keep(label, current[span.start : span.end]) + current[span.end :]
            )
        replace(_SIX_DIGITS, "[pincode]")
        # 4. city
        for city in sorted(cities, key=len, reverse=True):
            replace(_loose(city), "[city]")
        # 5. name: in full first, so that a part which is also a day word goes with the rest. A name on
        # file can hold invisible characters, which would hide it from every comparison.
        names = tuple(_INVISIBLE.sub("", name) for name in known.name_tokens)
        if len(names) > 1:
            replace(_loose(" ".join(names)), "[customer name]")
        for name in names:
            if len(name) >= 3 and name.casefold() not in DAY_WORDS:
                replace(_loose(name), "[customer name]")
        for word in re.findall(rf"[{_WORD}]+", current):
            if word.casefold() not in DAY_WORDS and any(sounds_like(word, n) for n in names):
                replace(_loose(word), "[customer name]")
        for pattern in (*_INTRODUCTIONS, _HERE):
            for match in reversed(list(pattern.finditer(current))):
                if _ROLE_WORDS.issuperset(re.findall(rf"[{_WORD}]+", match["name"].casefold())):
                    continue
                keep("[customer name]", match["name"])
                current = current[: match.start("name")] + "[customer name]" + current[match.end("name") :]
        # 6. long numbers (order ids, card numbers, mistyped pincodes and phones)
        replace(_LONG_NUMBER, "[number]")

        mapping = {placeholder: tuple(originals) for placeholder, originals in found.items()}
        return MaskedText(current, _token=_MASKER_TOKEN), mapping

    def mask_outbound(self, text: str, known: KnownPII) -> MaskedText:
        """The agent's own messages in ``recent_turns``: they carry the address, but never across lines.

        Line by line, because the address parser reads across lines and would take the question of the
        general opener for a part of the address. Not for text that a person typed.
        """
        lines = [str(self.mask(line, known)[0]) for line in text.split("\n")]
        return MaskedText("\n".join(lines), _token=_MASKER_TOKEN)
