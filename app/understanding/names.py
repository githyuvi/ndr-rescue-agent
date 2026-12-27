"""The name on file written in another script: "Ravi Kumar" typed as "रवि कुमार" or "ரவி குமார்"
(LLD 06 §3.4). Two words match when they are written in different scripts and sound the same.

A rough sound key, not a transliteration: it only has to recognise a name we already hold.
"""

import re

# consonant or independent vowel -> Latin, for Devanagari and Tamil
_LETTERS = dict(
    zip(
        "अआइईउऊएऐओऔऋकखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसहஅஆஇஈஉஊஎஏஐஒஓஔகஙசஜஞடணதநனபமயரறலளழவஶஷஸஹ",
        "a aa i ii u uu e ai o au ri k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l l v "
        "sh sh s h a aa i ii u uu e e ai o o au k n s j n t n t n n p m y r r l l l v sh sh s h".split(),
        strict=True,
    )
)
_SIGNS = dict(  # vowel signs, which replace the inherent "a"
    zip(
        "ािीुूेैोौृॉாிீுூெேைொோௌ",
        "aa i ii u uu e ai o au ri o aa i ii u uu e e ai o o au".split(),
        strict=True,
    )
)
_VIRAMA = "्்"
_NUKTA = "़"
_NASAL = "ंँ"
_LATIN = re.compile(r"[a-z]+")


def _latin(word: str) -> str | None:
    """``word`` in Latin letters, or None for a script this cannot read."""
    out: list[str] = []
    inherent = False  # the last consonant still carries its "a"
    for char in word:
        if char in _LETTERS:
            if inherent:
                out.append("a")
            out.append(_LETTERS[char])
            inherent = not "अ" <= char <= "औ" and not "அ" <= char <= "ஔ"
        elif char in _SIGNS:
            out.append(_SIGNS[char])
            inherent = False
        elif char in _VIRAMA:
            inherent = False
        elif char in _NASAL:
            if inherent:
                out.append("a")
            out.append("n")
            inherent = False
        elif char != _NUKTA:
            return None
    return "".join(out)


def _key(latin: str) -> str:
    """Spellings that one name can take fall together: Sharma and Sarma, Kumaar and Kumar."""
    text = re.sub(r"(?<=[kgcjtdpbs])h+", "", latin)
    text = text.translate(str.maketrans("gdbfzjqwy", "ktppcckvi"))
    text = text.replace("ee", "i").replace("oo", "u")
    return re.sub(r"(.)\1+", r"\1", text)


def sounds_like(word: str, name: str) -> bool:
    """``word`` is ``name`` in another script. Never within one script: that is an exact match."""
    word, name = word.casefold(), name.casefold()
    if bool(_LATIN.fullmatch(word)) == bool(_LATIN.fullmatch(name)):
        return False
    a = word if _LATIN.fullmatch(word) else _latin(word)
    b = name if _LATIN.fullmatch(name) else _latin(name)
    if not a or not b:
        return False
    a, b = _key(a), _key(b)
    # The inherent "a" at the end of a word is written in one script and not said in the other.
    return len(a) >= 3 and a.rstrip("a") == b.rstrip("a")
