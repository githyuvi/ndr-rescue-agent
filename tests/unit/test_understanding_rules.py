import shutil

import pytest

from app.core.enums import Flow, Language, Script, State
from app.core.errors import ConfigError
from app.understanding.rules import (
    LEXICON_DIR,
    Abuse,
    AddressOk,
    AddressText,
    CallbackRequest,
    Cancel,
    Discount,
    Lexicons,
    NeedsLLM,
    No,
    Rules,
    Stop,
    Yes,
    derive_language,
)
from app.understanding.script import detect_script, majority_script


@pytest.fixture(scope="module")
def rules() -> Rules:
    return Rules(Lexicons.load())


def check(rules: Rules, text: str, flow: Flow = Flow.RESCHEDULE, state: State = State.COLLECTING):
    return rules.check(text, state=state, flow=flow, language=None)


# ------------------------------------------------------------------------------------------- script


@pytest.mark.parametrize(
    "text,script",
    [
        ("kal aana", Script.LATIN),
        ("कल आना", Script.DEVANAGARI),
        ("நாளை வாருங்கள்", Script.TAMIL),
        ("நாளை காலை வாருங்கள் ok", Script.TAMIL),
        ("ok सर", Script.MIXED),
        ("👍🙂", Script.NONE),
        ("411021 !!", Script.NONE),
        ("", Script.NONE),
    ],
)
def test_detect_script(text, script):
    assert detect_script(text) is script


class U:
    def __init__(self, language: Language) -> None:
        self.language = language


@pytest.mark.parametrize(
    "text,u,previous,expected",
    [
        ("कल आना", None, Language.EN, Language.HI),
        ("நாளை", U(Language.EN), None, Language.TA),
        ("कल ok", None, None, Language.HI),
        ("come tomorrow", U(Language.EN), Language.HINGLISH, Language.EN),
        ("tomorrow", U(Language.HINGLISH), None, Language.HINGLISH),
        ("tomorrow", U(Language.HI), Language.EN, Language.EN),
        ("kal aana", None, Language.EN, Language.HINGLISH),
        ("tomorrow", None, Language.HINGLISH, Language.HINGLISH),
        ("tomorrow", None, Language.TA, Language.EN),
        ("411021", None, Language.TA, Language.TA),
        ("👍", None, None, Language.EN),
    ],
)
def test_derive_language(rules, text, u, previous, expected):
    assert derive_language(detect_script(text), u, text, previous, rules) is expected


def test_a_tie_goes_to_the_indian_script():
    assert majority_script("ab कख") is Script.DEVANAGARI


# --------------------------------------------------------------------------------------------- stop


@pytest.mark.parametrize("text", ["STOP", " stop. ", "Stop!!", "stop 🙏", "स्टॉप", "स्टॉप।", "ஸ்டாப்", "ஸ்டாப்!"])
def test_exact_stop_in_every_flow(rules, text):
    assert rules.is_exact_stop(text)
    for flow in Flow:
        assert check(rules, text, flow) == Stop()


STOP_PHRASES = [
    "stop messaging me",
    "Please stop sending messages.",
    "Don't message me!",
    "unsubscribe",
    "stop bhejna band karo",
    "message mat bhejo yaar",
    "bhai msg band karo",
    "मैसेज भेजना बंद करो",
    "कृपया मुझे मैसेज मत भेजो।",
    "மெசேஜ் அனுப்ப வேண்டாம்",
    "தயவுசெய்து எனக்கு மெசேஜ் அனுப்பாதீர்கள்",
]


@pytest.mark.parametrize("text", STOP_PHRASES)
def test_stop_phrases_opt_out_in_every_flow(rules, text):
    # In code, so that an opt-out does not depend on the model answering (gold CONV242).
    assert not rules.is_exact_stop(text)
    for flow in Flow:
        assert check(rules, text, flow) == Stop()


# A false STOP opts a customer out for good, so these matter most.
NOT_STOP = [
    # English
    "bus stop",
    "near the bus stop",
    "Flat 4, Bus Stop Road, pincode 560001",
    "don't stop",
    "don't stop messaging me",
    "stop calling me",
    "Stop wasting my time",
    "non stop",
    "stop at the gate",
    "please stop by tomorrow",
    "do not message me on Sunday, message me Monday",
    "stop messaging the old number, use this one",
    "message me, don't call",
    "can you stop the parcel at the hub",
    # Hinglish
    "bus stop ke paas",
    "Flat 4, Gandhi Nagar, bus stop ke paas, pincode 560001",
    "stop ke saamne wala ghar",
    "message mat bhejo, call karo",
    "message band karo! call karo",
    "call mat karo, message karo",
    "stop mat karo message bhejna",
    "parcel mat bhejo",
    "band karo",
    "bus stop pe aa jao",
    # Hindi
    "बस स्टॉप के पास",
    "स्टॉप के सामने",
    "मकान 4, गांधी नगर, बस स्टॉप के पास",
    "कॉल मत करो",
    "मैसेज करो",
    "मैसेज बंद मत करो",
    "बस स्टॉप",
    # Tamil
    "பஸ் ஸ்டாப் அருகில்",
    "பேருந்து ஸ்டாப்",
    "ஸ்டாப் எதிரில் உள்ள வீடு",
    "போன் செய்ய வேண்டாம்",
    "மெசேஜ் அனுப்புங்கள்",
    "இன்று அனுப்ப வேண்டாம்",
]


@pytest.mark.parametrize("text", NOT_STOP)
@pytest.mark.parametrize("flow", list(Flow))
def test_no_false_stop(rules, text, flow):
    assert not rules.is_exact_stop(text)
    assert check(rules, text, flow) != Stop()


# -------------------------------------------------------------------------------------------- abuse


@pytest.mark.parametrize(
    "text",
    [
        "This is the worst company, go to hell",
        "You people are useless idiots, stop wasting my time",
        "Pagal ho kya, baar baar message kyun",
        "Tum log bekaar ho, dimaag mat khao",
        "तुम लोग बेकार हो, परेशान मत करो।",
        "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
    ],
)
@pytest.mark.parametrize("flow", list(Flow))
def test_abuse(rules, text, flow):
    assert isinstance(check(rules, text, flow), Abuse)


@pytest.mark.parametrize(
    "text",
    [
        "Pagal Baba Mandir ke paas",
        "kutta hai ghar pe, gate ke bahar chhod dena",
        "the courier was stupid, come tomorrow",
        "போடி மெயின் ரோடு",
        "इस बेकार पते को बदलो",
    ],
)
def test_no_false_abuse(rules, text):
    assert not isinstance(check(rules, text, Flow.ADDRESS), Abuse)


# ------------------------------------------------------------------------------------------ yes / no


@pytest.mark.parametrize(
    "text",
    [
        "Yes, correct",
        "ok",
        "sure!",
        "Haan sahi hai",
        "theek hai ji",
        "हाँ, सही है",
        "जी ठीक है",
        "ஆம், சரி",
        "ஆம் சரி",
        "ஓகே",
    ],
)
@pytest.mark.parametrize("flow", list(Flow))
def test_yes_when_confirming(rules, text, flow):
    assert check(rules, text, flow, State.CONFIRMING) == Yes()


@pytest.mark.parametrize("text", ["no", "Nope.", "nahi", "galat hai", "नहीं", "गलत है", "இல்லை", "சரி இல்லை"])
@pytest.mark.parametrize("flow", list(Flow))
def test_no_when_confirming(rules, text, flow):
    assert check(rules, text, flow, State.CONFIRMING) == No()


@pytest.mark.parametrize("text", ["yes but Friday", "haan lekin kal", "nahi chahiye", "வேண்டாம்", "👍"])
def test_no_cover_goes_to_the_llm(rules, text):
    assert check(rules, text, Flow.RESCHEDULE, State.CONFIRMING) == NeedsLLM()


@pytest.mark.parametrize("text", ["yes", "no"])
def test_yes_and_no_only_count_when_confirming(rules, text):
    assert check(rules, text) == NeedsLLM()


def test_cover_is_limited_to_five_tokens(rules):
    assert check(rules, "yes yes yes yes yes yes", state=State.CONFIRMING) == NeedsLLM()


# -------------------------------------------------------------------------------------- address flow


@pytest.mark.parametrize(
    "text,expected",
    [
        ("cancel kar do", Cancel()),
        ("मुझे रद्द करना है", Cancel()),
        ("ரத்து செய்யுங்கள்", Cancel()),
        ("Discount do toh le lunga", Discount()),
        ("छूट दो तो ले लूँगा।", Discount()),
        ("தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.", Discount()),
        ("The address is correct", AddressOk()),
        ("address sahi hai", AddressOk()),
        ("पता सही है", AddressOk()),
        ("முகவரி சரி", AddressOk()),
        ("முகவரி சரி இல்லை", AddressText()),
        ("address sahi hai, pincode 560001", AddressText()),
        ("Flat 4, Gandhi Nagar, pincode 560001", AddressText()),
        ("kuch bhi", AddressText()),
    ],
)
def test_address_flow(rules, text, expected):
    assert check(rules, text, Flow.ADDRESS) == expected


@pytest.mark.parametrize("state", [State.OPENED, State.COLLECTING, State.CONFIRMING, State.CLOSED])
@pytest.mark.parametrize("text", ["", "👍", "kuch bhi", "deliver tomorrow", "560001", *NOT_STOP])
def test_address_flow_never_asks_for_the_llm(rules, text, state):
    assert check(rules, text, Flow.ADDRESS, state) != NeedsLLM()


# ------------------------------------------------------------------------------------------ loading


@pytest.mark.parametrize("damage", ["missing", "empty"])
def test_a_missing_or_empty_lexicon_fails_at_start_up(tmp_path, damage):
    directory = tmp_path / "lexicons"
    shutil.copytree(LEXICON_DIR, directory)
    victim = directory / "abuse.ta.txt"
    if damage == "missing":
        victim.unlink()
    else:
        victim.write_text("\n")
    with pytest.raises(ConfigError, match="abuse.ta.txt"):
        Lexicons.load(directory)


@pytest.mark.parametrize(
    "text",
    [
        "don't message me, call me",
        "Stop messaging me. Just call me",
        "message mat bhejo, call karo",
        "message band karo! call karo",
        "मैसेज मत भेजो, कॉल करो",
        "மெசேஜ் அனுப்ப வேண்டாம், கால் பண்ணுங்க",
    ],
)
@pytest.mark.parametrize("flow", list(Flow))
def test_no_messages_but_call_me_goes_to_the_desk(text: str, flow: Flow) -> None:
    """SD-34: not an opt-out."""
    result = Rules(Lexicons.load()).check(text, state=State.COLLECTING, flow=flow, language=None)
    assert result == CallbackRequest()


@pytest.mark.parametrize(
    "text",
    [
        "call me",
        "don't message me",
        "don't message or call me",
        "message me, don't call",
        "call mat karo, message karo",
        "stop calling me",
    ],
)
def test_other_call_messages_are_not_a_callback_request(text: str) -> None:
    result = Rules(Lexicons.load()).check(text, state=State.COLLECTING, flow=Flow.ADDRESS, language=None)
    assert result != CallbackRequest()


@pytest.mark.parametrize("text", ["बंद करो ये सब, STOP", "enough of this. stop"])
def test_an_opt_out_inside_a_longer_message_in_the_address_flow(rules, text):
    assert check(rules, text, Flow.ADDRESS) == Stop()


@pytest.mark.parametrize(
    "text", ["bus stop ke paas", "Gandhi Road, stop, near the gate", "don't stop messaging me"]
)
def test_a_stop_beside_an_address_is_not_an_opt_out(rules, text):
    assert check(rules, text, Flow.ADDRESS) != Stop()


@pytest.mark.parametrize(
    "text",
    [
        "haan ye sahi hai",
        "bilkul sahi, aage badho",
        "haan ekdum sahi hai",
        "ஆம், இதே முகவரி சரி",
        "ha thik ache",
        "ಹೌದು",
        "ਹਾਂ ਜੀ",
    ],
)
def test_a_fuller_yes_to_an_address(rules, text):
    assert check(rules, text, Flow.ADDRESS, State.CONFIRMING) == Yes()


@pytest.mark.parametrize(
    "text", ["ye sahi nahi hai", "is this correct?", "haan but pincode galat", "this is the address"]
)
def test_not_a_yes_to_an_address(rules, text):
    assert check(rules, text, Flow.ADDRESS, State.CONFIRMING) == AddressText()
