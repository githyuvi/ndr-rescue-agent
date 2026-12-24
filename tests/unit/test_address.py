import unicodedata

import pytest

from app.core.enums import Language
from app.domain.address import (
    AddressDraft,
    AddressProposal,
    detect_spans,
    format_address,
    parse_address,
)
from app.domain.pincode import pincode_format
from tests.unit.address_paraphrases import PARAPHRASES


def norm(value: str | None) -> str | None:
    if value is None:
        return None
    return " ".join(unicodedata.normalize("NFC", value).casefold().replace(",", " ").split()).strip(" .")


def parsed(message: str) -> tuple[str | None, str | None, str | None]:
    result = parse_address(message, AddressDraft())
    return norm(result.draft.line1), norm(result.draft.landmark), result.pincode_candidate


# The sentence patterns of the sample conversations, rebuilt with invented addresses.
LINE = "Flat 8, Rose Residency, Sector 4"
PATTERNS = [
    f"The address is wrong. It is {LINE}, near Big Mall, pincode 560001",
    f"House no is missing. Full address: {LINE}, landmark Big Mall, 560001",
    f"Address galat hai. {LINE}, Big Mall ke paas, pincode 560001",
    f"Ghar ka number missing tha. {LINE}, landmark Big Mall, pin 560001",
    f"पता गलत है। {LINE}, Big Mall के पास, पिनकोड 560001",
    f"முகவரி தவறு. {LINE}, Big Mall அருகில், பின்கோடு 560001",
]


@pytest.mark.parametrize("message", PATTERNS)
def test_sample_patterns_parse_exactly(message):
    assert parsed(message) == (norm(LINE), "big mall", "560001")


@pytest.mark.parametrize(
    "message",
    ["Sorry, it is 560001", "माफ़ कीजिए, 560001 है", "Sorry, 560001 hai", "மன்னிக்கவும், 560001"],
)
def test_pincode_correction_supplies_only_the_pincode(message):
    previous = AddressDraft(line1=LINE, landmark="Big Mall")
    result = parse_address(message, previous)
    assert result.added == {"pincode"}
    assert result.draft == previous.model_copy(update={"pincode": "560001"})
    assert result.missing == ()


def test_paraphrase_accuracy():
    assert len(PARAPHRASES) >= 100
    assert {row[0] for row in PARAPHRASES} == {"en", "hinglish", "hi", "ta"}
    wrong = [
        message
        for _, message, line1, landmark, pincode in PARAPHRASES
        if parsed(message) != (norm(line1), norm(landmark), pincode)
    ]
    for language in ("en", "hinglish", "hi", "ta"):
        rows = [row for row in PARAPHRASES if row[0] == language]
        assert sum(row[1] not in wrong for row in rows) / len(rows) >= 0.9, (language, wrong)


@pytest.mark.parametrize(
    "raw,digits,reason",
    [
        ("560001", "560001", "ok"),
        ("560 001", "560001", "ok"),
        ("५६०००१", "560001", "ok"),
        ("௫௬௦௦௦௧", "560001", "ok"),
        ("56000", "56000", "too_short"),
        ("5600011", "5600011", "too_long"),
        ("060001", "060001", "leading_zero"),
        ("56OOO1", None, "not_digits"),
        ("", None, "not_digits"),
    ],
)
def test_pincode_format(raw, digits, reason):
    assert pincode_format(raw) == (digits, reason)


def test_bad_pincode_is_reported_and_clears_the_old_one():
    previous = AddressDraft(line1=LINE, landmark="Big Mall", pincode="560001")
    result = parse_address("pincode 41102", previous)
    assert (result.pincode_candidate, result.pincode_format) == ("41102", "too_short")
    assert result.draft.pincode is None
    assert result.added == frozenset()
    assert result.missing == ("pincode",)


def test_spaced_and_devanagari_pincodes():
    assert parsed("411 021")[2] == "411021"
    assert parsed("४११०२१")[2] == "411021"


def test_landmark_is_stored_without_its_marker():
    # DEV-004
    assert parsed("mandir ke paas")[1] == "mandir"
    assert parsed("near City Mall")[1] == "city mall"


def test_merging_two_messages_and_a_correction():
    first = parse_address(f"{LINE}, near Big Mall", AddressDraft())
    assert first.missing == ("pincode",)
    second = parse_address("560001", first.draft)
    assert second.missing == ()
    third = parse_address("near Town Hall", second.draft.model_copy(update={"pincode_status": "serviceable"}))
    assert third.added == {"landmark"}
    assert third.draft.landmark == "Town Hall"
    assert (third.draft.line1, third.draft.pincode) == (second.draft.line1, "560001")
    assert third.draft.pincode_status == "serviceable"  # no new pincode
    fourth = parse_address("560002", third.draft)
    assert fourth.draft.pincode_status == "unchecked"


@pytest.mark.parametrize(
    "message,city",
    [
        (f"{LINE}, Pune 411001", "Pune"),
        ("city: Nashik", "Nashik"),
        ("Flat 8, Mysore Road, near Big Mall", None),
    ],
)
def test_city_only_when_named(message, city):
    assert parse_address(message, AddressDraft()).draft.city == city


@pytest.mark.parametrize(
    "message",
    [
        "ok",
        "haan",
        "kal bhej do",
        "address badal do",
        "पता बदलना है",
        "முகவரி தவறு",
        "I will not be there tomorrow",
        "Deliver on 26th evening",
        "5 baje aana",
        "tomorrow between 4 and 6",
        "My last 2 parcels came late",
        "Give me 20% discount",
        "my number is 9000000001",
    ],
)
def test_talk_is_not_an_address(message):
    result = parse_address(message, AddressDraft())
    assert result.added == frozenset()
    assert result.missing == ("line1", "landmark", "pincode")


@pytest.mark.parametrize("message", [row[1] for row in PARAPHRASES])
def test_detect_spans_matches_the_parser(message):
    text = " ".join(unicodedata.normalize("NFC", message).split(" "))
    spans = detect_spans(text)
    assert all(a.end <= b.start for a, b in zip(spans, spans[1:], strict=False))
    result = parse_address(message, AddressDraft())
    kinds = {span.kind for span in spans}
    assert bool(result.draft.line1) == ("line1" in kinds)
    assert bool(result.draft.landmark) == ("landmark" in kinds)
    assert bool(result.pincode_candidate) == bool(kinds & {"pincode", "pin_candidate"})


@pytest.mark.parametrize("language", list(Language))
def test_format_address(language):
    text = format_address(
        AddressProposal(line1=LINE, landmark="Big Mall", city="Pune", pincode="411001"), language
    )
    assert text.startswith(LINE) and "Big Mall" in text and text.endswith("Pune – 411001")


@pytest.mark.parametrize(
    "message,line1,landmark",
    [
        ("kindly update it to 30 Cedar Residency, across from East Mall", "30 Cedar Residency", "east mall"),
        ("I stay at 22 Fern Colony, just behind the water tank", "22 Fern Colony", "water tank"),
        ("Flat 7, Cedar Society. Landmark would be the old temple", "Flat 7, Cedar Society", "old temple"),
        ("Gali number 2, makaan 14, petrol pump ke just saamne", "Gali number 2, makaan 14", "petrol pump"),
        ("வீட்டு எண் 9, பூ தெரு, பூங்கா அருகில் உள்ளது", "வீட்டு எண் 9, பூ தெரு", "பூங்கா"),
    ],
)
def test_conversational_wrapping_is_not_part_of_the_address(message, line1, landmark):
    assert parsed(message)[:2] == (norm(line1), norm(landmark))
