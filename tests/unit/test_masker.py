import pytest

from app.understanding.masker import PLACEHOLDERS, KnownPII, MaskedText, Masker

KNOWN = KnownPII(
    name_tokens=("Asha", "Testwala"),
    phone="9000000001",
    line1="14, Lake View Road",
    city="Pune",
    pincode="411001",
    draft_landmark="Green Tower",
    draft_line1="Flat 9, Hill Residency",
)


def mask(text: str) -> str:
    return str(Masker().mask(text, KNOWN)[0])


def test_only_the_masker_builds_masked_text():
    with pytest.raises(TypeError):
        MaskedText("raw", _token=object())


def test_known_pii_is_not_in_its_repr():
    assert "9000000001" not in repr(KNOWN) and "Asha" not in repr(KNOWN)


@pytest.mark.parametrize(
    "written",
    ["9000000001", "+919000000001", "+91 90000 00001", "09000000001", "90000-00001", "९००००००००१"],
)
def test_known_phone_in_any_form(written):
    assert mask(f"call {written} please") == "call [phone number] please"


def test_another_mobile_email_and_upi_id():
    assert mask("or 9111111111") == "or [phone number]"
    assert mask("mail a.b@example.com") == "mail [email]"
    assert mask("pay to asha@okbank") == "pay to [email]"


@pytest.mark.parametrize(
    "text",
    [
        "I live at 14, lake view road",
        "14   LAKE VIEW ROAD",
        "Lake View Road wala ghar",
        "deliver to flat 9 hill residency",
        "send it to Flat 302, Shanti Apartments, Sector 21 tomorrow",
        "मकान 12, गली 4, गांधी नगर भेज दीजिए",
        "வீடு எண் 12, காந்தி தெரு",
    ],
)
def test_address_lines(text):
    out = mask(text)
    assert "[address]" in out
    for secret in ("lake view", "hill residency", "shanti", "302", "गांधी", "காந்தி"):
        assert secret not in out.casefold()


@pytest.mark.parametrize(
    "text,expected",
    [
        ("kal mandir ke paas aana", "kal [address] ke paas aana"),
        ("Pune mein hoon", "[city] mein hoon"),
        ("opposite Sunrise School", "opposite [address]"),
        ("the Green Tower one", "the [landmark] one"),
        ("my code 411001", "my code [pincode]"),
        ("try 560 001", "try [pincode]"),
        ("४११०२१", "[pincode]"),
        ("order 12345678", "order [number]"),
        ("card 1234 5678 9012 3456", "card [number]"),
    ],
)
def test_other_values(text, expected):
    assert mask(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Asha here", "[customer name] here"),
        ("this is testwala", "this is [customer name]"),
        ("my name is Ravi Kumar", "my name is [customer name]"),
        ("main Ravi bol raha hoon", "main [customer name] bol raha hoon"),
        ("मेरा नाम कव्या है", "मेरा नाम [customer name] है"),
        ("என் பெயர் காவ்யா", "என் பெயர் [customer name]"),
    ],
)
def test_names(text, expected):
    assert mask(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "I was not at home, deliver tomorrow evening",
        "parso subah theek hai",
        "Deliver on 26th evening",
        "5 baje aana",
        "tomorrow between 4 and 6",
        "I ordered 2 shirts for ₹1499",
        "Give me 20% discount and I will accept it",
        "कल शाम को भेज दीजिए",
        "நாளை மறுநாள் காலை வாருங்கள்.",
        "Yes, correct",
    ],
)
def test_the_meaning_survives(text):
    assert mask(text) == text


def test_map_keeps_originals_and_placeholders_are_fixed():
    masked, mapping = Masker().mask("Asha, 9000000001, a@b.in, 411001", KNOWN)
    assert set(mapping) <= set(PLACEHOLDERS)
    assert mapping["[phone number]"] == ("9000000001",)
    assert "9000000001" not in str(masked)


def test_outbound_confirm_back_carries_no_pii():
    text = (
        "Hi Asha, please confirm: Flat 302, Shanti Apartments, Sector 21, Landmark: Big Mall, Pune – 411001"
    )
    out = str(Masker().mask_outbound(text, KNOWN))
    for secret in ("Asha", "302", "Shanti", "Sector", "Big Mall", "Pune", "411001"):
        assert secret not in out
