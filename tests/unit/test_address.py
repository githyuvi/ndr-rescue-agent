import time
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


def line1_after(*messages: str) -> str | None:
    draft = AddressDraft()
    for message in messages:
        draft = parse_address(message, draft).draft
    return draft.line1


@pytest.mark.parametrize(
    "messages,line1",
    [
        # the house number first, as people type it
        (("House no 14", "2nd Cross, Indira Nagar"), "House no 14, 2nd Cross, Indira Nagar"),
        (("Flat 9", "Sunrise Heights"), "Flat 9, Sunrise Heights"),
        (("C-204", "Palm Grove Apartments"), "C-204, Palm Grove Apartments"),
        (("Shop no 5", "MG Road"), "Shop no 5, MG Road"),
        (("Flat 9", "Tower B", "Sunrise Heights"), "Flat 9, Tower B, Sunrise Heights"),
        (("makaan 14", "gali 3, Ram Colony"), "makaan 14, gali 3, Ram Colony"),
        (("मकान 14", "राम नगर"), "मकान 14, राम नगर"),
        (("வீட்டு எண் 9", "காந்தி நகர்"), "வீட்டு எண் 9, காந்தி நகர்"),
        # the house number last
        (("Sunrise Heights", "Flat 9"), "Flat 9, Sunrise Heights"),
        (("Ram Colony", "Plot 7, Gali 3, Ram Colony"), "Plot 7, Gali 3, Ram Colony"),
        # two numbers that belong together
        (("Plot 14", "Flat 2, Lotus Residency"), "Flat 2, Plot 14, Lotus Residency"),
        # more detail for a finished line
        (("Flat 9, Sunrise Heights", "2nd floor"), "Flat 9, Sunrise Heights, 2nd floor"),
        # a corrected number keeps the rest
        (("Flat 302, Lotus Residency, Sector 9", "sorry, flat 303"), "flat 303, Lotus Residency, Sector 9"),
        (("Flat 302, Lotus Residency", "haan, par flat 303 hai"), "flat 303, Lotus Residency"),
        (("Flat 3B Sunrise Towers", "Flat 4B"), "Flat 4B, Sunrise Towers"),
        (("Flat 12, Lotus Residency, Sector 9", "Sector 8"), "Flat 12, Lotus Residency, Sector 8"),
        (("H.No. 88, Station Road", "house number 89"), "house number 89, Station Road"),
        # a whole new address replaces the old one
        (("Flat 12, Lotus Residency", "House 45, 3rd Cross"), "House 45, 3rd Cross"),
        (("Flat 9", "Flat 9, Sunrise Heights"), "Flat 9, Sunrise Heights"),
        # nothing changes
        (("Flat 9, Sunrise Heights", "Sunrise Heights"), "Flat 9, Sunrise Heights"),
        (("Flat 9, Sunrise Heights", "ok"), "Flat 9, Sunrise Heights"),
    ],
)  # fmt: skip
def test_line1_over_several_messages(messages, line1):
    assert line1_after(*messages) == line1


def test_line1_does_not_grow_without_end():
    draft = AddressDraft()
    for number in range(200):
        draft = parse_address(f"{'Long ' * 5}Colony {number}", draft).draft
    assert len(draft.line1) <= 300


@pytest.mark.parametrize("piece", ["1", "1a", "1-", "a ", "no ", "1/a", "flat ", "flat 1 ", ".", "-", " "])
def test_a_long_odd_message_is_read_quickly(piece):
    started = time.perf_counter()
    for end in ("", "_", "é"):
        message = f"flat {piece * 2000}"[:1990] + end
        detect_spans(message)
        draft = parse_address(message, AddressDraft()).draft
        parse_address("Flat 9", draft)
    assert time.perf_counter() - started < 5  # it takes well under a second


@pytest.mark.parametrize("message", ["14", "2", "28/12", "3B", "flat", "room"])
def test_a_short_message_without_a_clear_house_number_is_not_an_address(message):
    assert parse_address(message, AddressDraft()).added == frozenset()


@pytest.mark.parametrize(
    "text,line1",
    [
        ("The address was wrong. Flat 4B, Palm Court, 2nd Lane", "Flat 4B, Palm Court, 2nd Lane"),
        ("ji pura pata ye hai: Flat 5B, Noor Residency, Park Road", "Flat 5B, Noor Residency, Park Road"),
        ("पता गलत लिखा था। Flat 21, Orchid Heights, 4th Main", "Flat 21, Orchid Heights, 4th Main"),
        ("Rose Apartments. Flat 12, MG Road", "Rose Apartments, Flat 12, MG Road"),
        ("Orbit Park, Block A, 2nd Floor, Ring Road", "Orbit Park, Block A, 2nd Floor, Ring Road"),
        ("ਮਕਾਨ 45, ਗੁਰੂ ਨਾਨਕ ਨਗਰ, ਗਲੀ 3", "ਮਕਾਨ 45, ਗੁਰੂ ਨਾਨਕ ਨਗਰ, ਗਲੀ 3"),
        ("ఇంటి నంబర్ 5-21, గాంధీ నగర్, రెండో వీధి", "ఇంటి నంబర్ 5-21, గాంధీ నగర్, రెండో వీధి"),
    ],
)
def test_line1_without_the_talk_around_it(text, line1):
    assert parse_address(text, AddressDraft()).draft.line1 == line1


def test_a_short_place_name_is_taken_when_only_the_landmark_is_missing():
    previous = AddressDraft(line1="H-12, Sector 7", pincode="110075")
    assert parse_address("Metro Station", previous).draft.landmark == "Metro Station"
    for reply in ("thank you", "no landmark here sir", "call me", "Metro Station se aage jana hai"):
        assert parse_address(reply, previous).draft.landmark is None
    assert parse_address("Metro Station", AddressDraft()).draft.landmark is None


@pytest.mark.parametrize("text", ["I shifted to a new flat last week", "I moved to my new house yesterday"])
def test_news_of_a_move_is_not_a_line_of_the_address(text):
    assert parse_address(text, AddressDraft()).draft.line1 is None


@pytest.mark.parametrize(
    ("message", "line1", "landmark"),
    [
        (
            "No 7, Palm Grove Layout, 2nd Main, opp Lakshmi school, pin 560076",
            "No 7 Palm Grove Layout 2nd Main",
            "Lakshmi school",
        ),
        (
            "No 45, 3rd Cross, 6th Main, Lakeview Layout, near Raju bakery, pin 999999",
            "No 45 3rd Cross 6th Main Lakeview Layout",
            "Raju bakery",
        ),
        (
            "Post Box No 118, Rajpur Road, near Head Post Office, 500020",
            "Post Box No 118 Rajpur Road",
            "Head Post Office",
        ),
        ("No. 12/3 Gandhi Road, 560001", "No. 12/3 Gandhi Road", None),
        # a label ending in a colon: the talk before it goes too, and so does "thikana" (address)
        (
            "amar thikana bhul chilo, notun thikana: Flat 3A, Lake View Apartments, "
            "Gariahat Road, near Hari Mandir, 700029",
            "Flat 3A Lake View Apartments Gariahat Road",
            "Hari Mandir",
        ),
        (
            "Sorry for the trouble, new address: Flat 3A, Lake View Apartments, 700029",
            "Flat 3A Lake View Apartments",
            None,
        ),
    ],
)
def test_no_before_a_number_is_part_of_the_house_number(message, line1, landmark):
    assert parsed(message)[:2] == (norm(line1), norm(landmark))


@pytest.mark.parametrize(
    "message", ["no, the pincode is 560076", "no 5 pm works", "No, please do not change it"]
)
def test_no_as_an_answer_is_not_a_line1(message):
    assert parse_address(message, AddressDraft()).draft.line1 is None
