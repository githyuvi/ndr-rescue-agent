"""Reason codes and languages as the TMS may spell them (SD-58)."""

import pytest

from app.core.enums import Language, ReasonCode, ReasonReading
from app.domain.address import address_hint
from app.domain.reasons import known_reason, read_language


@pytest.mark.parametrize("code", list(ReasonCode))
def test_our_own_codes_are_known_in_any_spelling(code) -> None:
    spaced = code.value.replace("_", " ")
    for raw in (code.value, code.value.lower(), f"  {code.value} ", spaced.title(), spaced.replace(" ", "-")):
        assert known_reason(raw) is code


@pytest.mark.parametrize("raw", ["", "  ", "gibberish", "CUSTOMER_UNAVAILABLE", "ADDRESS", "ADDRESS_ISSUES"])
def test_other_codes_are_not_guessed(raw) -> None:
    assert known_reason(raw) is None


@pytest.mark.parametrize(
    ("raw", "language"),
    [
        ("en", Language.EN),
        ("EN", Language.EN),
        ("English", Language.EN),
        ("en-IN", Language.EN),
        ("hi_IN", Language.HI),
        (" Hindi ", Language.HI),
        ("हिंदी", Language.HI),
        ("TAMIL", Language.TA),
        ("ta-LK", Language.TA),
        ("தமிழ்", Language.TA),
        ("hinglish", Language.HINGLISH),
        ("hi-Latn", Language.HINGLISH),
        ("hi-Latn-IN", Language.HINGLISH),
    ],
)
def test_clear_language_names_are_understood(raw, language) -> None:
    assert read_language(raw) is language


@pytest.mark.parametrize("raw", [None, "", "  ", "mr", "python", "xyz!!", "enormous", "-", "hi there"])
def test_anything_else_is_no_language(raw) -> None:
    assert read_language(raw) is None


def test_a_reading_gives_the_reason_it_stands_for() -> None:
    assert {r.reason for r in ReasonReading} == {*ReasonCode, None}
    assert ReasonReading.NOT_FIXABLE.reason is None and ReasonReading.UNKNOWN.reason is None


@pytest.mark.parametrize(
    ("line1", "shown"),
    [
        ("108, Civil Lines", "Civil Lines, Mumbai 400013"),
        ("Flat 4B, Sunrise Apartments, MG Road", "Sunrise Apartments, MG Road, Mumbai 400013"),
        ("Flat B, Rose Villa", "Rose Villa, Mumbai 400013"),
        ("H. No. C, Shanti Nagar", "Shanti Nagar, Mumbai 400013"),
        ("12 MG Road", "Mumbai 400013"),
        ("१०८, सिविल लाइन्स", "सिविल लाइन्स, Mumbai 400013"),
        ("", "Mumbai 400013"),
    ],
)
def test_the_address_shown_to_an_unconfirmed_customer_has_no_house_number(line1, shown) -> None:
    assert address_hint(line1, "Mumbai", "400013") == shown
