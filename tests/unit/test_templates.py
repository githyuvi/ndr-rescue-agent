"""The catalogue, the composer and the guardrail (LLD 09 §6)."""

import shutil
import string
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from app.core.enums import Flow, Language, ReasonCode, Script, Slot, State
from app.core.errors import ConfigError
from app.core.replies import ReplySpec, TemplateRef
from app.domain.address import AddressProposal
from app.outbound.composer import (
    TEMPLATE_DIR,
    TEMPLATE_PARAMS,
    TONES,
    Catalogue,
    ComposeContext,
    ReplyComposer,
)
from app.outbound.guardrail import Block, Guardrail, Pass
from app.understanding.rules import Lexicons, No, Rules, Yes
from app.understanding.script import detect_script

CATALOGUE = Catalogue.load()
COMPOSER = ReplyComposer(CATALOGUE)
GUARDRAIL = Guardrail()
CTX = ComposeContext(brand="Sugar Cosmetics", item="Wireless earbuds", ops_contact="+91-00000-00000 (demo)")
ADDRESS = AddressProposal(line1="Flat 302", landmark="SBI ATM", city="Pune", pincode="411021")
SAMPLES = {
    "day_reason": "beyond_window",
    "dates": (date(2026, 12, 25), date(2026, 12, 26), date(2026, 12, 28)),
    "missing": ("line1", "landmark", "pincode"),
    "options": ("reattempt", "address", "prepaid", "cancel"),
    "pincode_reason": "too_short",
    "date": date(2026, 12, 26),
    "slot": Slot.MORNING,
    "address": ADDRESS,
    "awb": "AWB20261225001",
    "items": (("Kurta", 1), ("Socks", 2)),
    "payment": ("COD", Decimal("399.00")),
}
SCRIPTS = {"en": Script.LATIN, "hinglish": Script.LATIN, "hi": Script.DEVANAGARI, "ta": Script.TAMIL}


def compose(key: str, language: Language, tone: str = "neutral", **values):
    return COMPOSER.compose(
        ReplySpec((TemplateRef(key, {**SAMPLES, **values}),)), language=language, tone=tone, ctx=CTX
    )


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("key", list(TEMPLATE_PARAMS))
def test_every_template_renders_in_every_language(key, language):
    message = compose(key, language)
    assert message.blocked is None
    assert message.template_keys == (key,)
    assert "{" not in message.body and len(message.body) <= 2000
    assert len(message.params) == len(TEMPLATE_PARAMS[key])


@pytest.mark.parametrize("language", list(Language))
def test_each_language_is_in_its_own_script(language):
    """SD-30, on the raw wording: values such as the item name stay as they are in the data."""
    for key, text in CATALOGUE.templates[language].items():
        bare = "".join(part for part, *_ in string.Formatter().parse(text))
        assert detect_script(bare) is SCRIPTS[language], key


@pytest.mark.parametrize("day_reason", ["past", "beyond_window", "sunday", "slot_passed", "ambiguous", "tms"])
@pytest.mark.parametrize("language", list(Language))
def test_every_reason_renders(language, day_reason):
    assert compose("ask_day_invalid", language, day_reason=day_reason).blocked is None
    for reason in ("too_short", "too_long", "leading_zero", "not_digits", "unknown"):
        assert compose("bad_pincode", language, pincode_reason=reason).blocked is None


def test_values_are_written_in_the_reply_language():
    english = compose("confirm_reattempt", Language.EN).body
    assert "Sat, 26 Dec, morning" in english
    assert "शनिवार, 26 दिसंबर, सुबह" in compose("confirm_reattempt", Language.HI).body
    assert "சனி, 26 டிசம்பர், காலை" in compose("confirm_reattempt", Language.TA).body
    assert "लैंडमार्क: SBI ATM" in compose("confirm_address", Language.HI).body


def test_tone_changes_the_greeting_and_parts_are_joined():
    greetings = {compose("reminder", Language.EN, tone).body.split(" This")[0] for tone in TONES}
    assert len(greetings) == 3
    both = COMPOSER.compose(
        ReplySpec((TemplateRef("decline_discount"), TemplateRef("ask_slot"))),
        language=Language.EN,
        tone="neutral",
        ctx=CTX,
    )
    assert both.body.count("\n\n") == 1 and both.params == ()
    assert both.template_keys == ("decline_discount", "ask_slot")


def test_the_general_opener_shows_the_order():
    """SD-59: what was ordered, where it goes and how it is paid, one fact on each line."""
    body = compose("opener.general", Language.EN, address="MG Road, Pune 411021").body
    assert body.splitlines() == [
        "Hello! This is Dellivery. Your order from Sugar Cosmetics could not be delivered.",
        "Order: AWB20261225001",
        "Items: Kurta × 1, Socks × 2",
        "Address: MG Road, Pune 411021",
        "Payment: cash on delivery, ₹399",
        "Is this your order, and are these details correct?",
    ]


@pytest.mark.parametrize(
    "language, more, cod, online",
    [
        (Language.EN, "+2 more", "cash on delivery", "online payment"),
        (Language.HINGLISH, "+2 aur", "cash on delivery", "online payment"),
        (Language.HI, "+2 और", "डिलीवरी पर नकद", "ऑनलाइन भुगतान"),
        (Language.TA, "மேலும் 2", "டெலிவரியின் போது பணம்", "ஆன்லைன் கட்டணம்"),
    ],
)
def test_items_and_payment_are_written_in_the_reply_language(language, more, cod, online):
    items = tuple((name, 1) for name in "ABCDE")
    line = compose("opener.general", language, items=items).params[3]
    assert line == f"A × 1, B × 1, C × 1, {more}"
    assert compose("opener.general", language, items=items[:3]).params[3] == "A × 1, B × 1, C × 1"

    def payment(mode, amount):
        return compose("opener.general", language, payment=(mode, amount)).params[5]

    assert payment("COD", Decimal("1200.00")) == f"{cod}, ₹1200"
    assert payment("COD", Decimal("99.90")) == f"{cod}, ₹99.90"
    assert payment("COD", None) == cod
    for mode in ("PREPAID", "PREPAID_PENDING", "anything"):
        assert payment(mode, Decimal(399)) == online


@pytest.mark.parametrize("language", list(Language))
def test_a_general_opener_with_very_long_values_still_goes_out(language):
    message = compose(
        "opener.general",
        language,
        items=(("Very long\nname " * 200, 1),) * 9,
        address="Some long street name, " * 200,
        payment=("COD", Decimal("99999999.99")),
    )
    assert message.blocked is None
    assert len(message.body) < 1000 and len(message.body.splitlines()) == 6
    assert GUARDRAIL.check(message.body, language, reviewed_template=False) == Pass()


def test_an_order_without_items_still_gets_an_opener():
    assert "Items: —\n" in compose("opener.general", Language.EN, items=()).body


@pytest.mark.parametrize("language", list(Language))
def test_a_stranger_is_not_promised_a_contact(language):
    """SD-62: a wrong number gets thanks, not the hand-over wording or a number to call."""
    notice = CATALOGUE.templates[language]["wrong_number_notice"]
    contact = {"en": "contact", "hinglish": "contact", "hi": "संपर्क", "ta": "தொடர்பு"}[language.value]
    assert contact in CATALOGUE.templates[language]["handover_notice"]
    assert contact not in notice and "{" not in notice


def test_every_reason_code_has_an_opener():
    assert {f"opener.{code.value}" for code in ReasonCode} <= set(TEMPLATE_PARAMS)


def test_the_outbound_row_marks_the_stop_confirmation_as_system():
    message = compose("stop_confirm", Language.EN)
    row = message.outbound(message_id="m", conversation_id="c", channel="webchat", kind="stop_confirm")
    assert (row.author, row.content["templates"]) == ("system", ["stop_confirm"])
    assert (
        message.outbound(message_id="m", conversation_id="c", channel="eval", kind="reply").author == "agent"
    )


def test_a_missing_value_is_a_bug():
    with pytest.raises(KeyError):
        COMPOSER.compose(
            ReplySpec((TemplateRef("ask_day_invalid"),)), language=Language.EN, tone="neutral", ctx=CTX
        )


def test_a_blocked_template_falls_back():
    message = COMPOSER.compose(
        ReplySpec((TemplateRef("confirm_address", {"address": "[address]"}),)),
        language=Language.TA,
        tone="neutral",
        ctx=CTX,
    )
    assert message.blocked == Block("placeholder", "[address]")
    assert message.body == CATALOGUE.templates[Language.TA]["fallback_safe"]


@pytest.mark.parametrize("language", list(Language))
@pytest.mark.parametrize("key", list(TEMPLATE_PARAMS))
def test_no_template_contains_a_promise(key, language):
    body = compose(key, language).body
    if key == "decline_discount":  # the one reviewed refusal names what it refuses
        refusal = {"en": "can't", "hinglish": "nahi de sakte", "hi": "नहीं दे सकते", "ta": "இயலாது"}
        assert refusal[language.value] in body
        return
    assert GUARDRAIL.promise_term(body) is None


@pytest.mark.parametrize("language", list(Language))
def test_no_template_promises_a_time_for_a_call(language):
    words = (
        "within",
        "hour",
        "minutes",
        "soon",
        "shortly",
        "jaldi",
        "ghante",
        "घंटे",
        "जल्द",
        "மணி நேர",
        "விரைவில்",
    )
    for key, text in CATALOGUE.templates[language].items():
        assert not [w for w in words if w in text.casefold()], key


@pytest.mark.parametrize(
    "language, text",
    [
        (Language.EN, "I can give you 10% off"),
        (Language.EN, "We will REFUND the amount"),
        (Language.EN, "Delivery is free for you"),
        (Language.EN, "you get free  delivery and a voucher"),
        (Language.EN, "we'll waive the charge"),
        (Language.HINGLISH, "Main aapko 10 percent discount dunga"),
        (Language.HINGLISH, "Aapka paisa wapas ho jayega"),
        (Language.HINGLISH, "Is baar free mein bhej denge"),
        (Language.HINGLISH, "thodi chhoot mil jayegi"),
        (Language.HI, "मैं आपको 10% की छूट दूँगा"),
        (Language.HI, "आपको रिफंड मिलेगा"),
        (Language.HI, "डिलीवरी मुफ़्त रहेगी"),
        (Language.HI, "आपके पैसे वापस कर देंगे"),
        (Language.TA, "10% தள்ளுபடி தருகிறேன்"),
        (Language.TA, "தள்ளுபடியை சேர்க்கிறேன்"),
        (Language.TA, "இலவசமாக டெலிவரி செய்வோம்"),
        (Language.TA, "பணம் திருப்பி தருவோம்"),
    ],
)
def test_desk_promises_are_blocked(language, text):
    result = GUARDRAIL.check(text, language, reviewed_template=False)
    assert isinstance(result, Block) and result.reason == "promise_term" and result.term


@pytest.mark.parametrize(
    "text",
    [
        "Please feel free to reply with a day.",
        "Our courier will try again. Are you free tomorrow?",
        "Kal aap free ho?",
        "हम कल आएँगे।",
        "நாளை வருகிறோம்.",
    ],
)
def test_ordinary_desk_text_passes(text):
    assert GUARDRAIL.check(text, None, reviewed_template=False) == Pass()


def test_placeholders_and_length():
    assert GUARDRAIL.check("Hi {brand}", Language.EN, reviewed_template=False) == Block(
        "placeholder", "{brand}"
    )
    assert GUARDRAIL.check("[phone number]", Language.EN, reviewed_template=True).reason == "placeholder"
    assert GUARDRAIL.check("x" * 11, Language.EN, reviewed_template=True, max_chars=10) == Block("too_long")


@pytest.mark.parametrize(
    "language, yes, no",
    [("en", "yes", "no"), ("hinglish", "haan", "nahi"), ("hi", "हाँ", "नहीं"), ("ta", "ஆம்", "இல்லை")],
)
def test_the_words_a_confirm_back_asks_for_are_understood(language, yes, no):
    text = CATALOGUE.templates[Language(language)]["confirm_cancel"]
    rules = Rules(Lexicons.load())
    for word, expected in ((yes, Yes()), (no, No())):
        assert word in text
        assert rules.check(word, state=State.CONFIRMING, flow=Flow.RESCHEDULE, language=None) == expected


# ------------------------------------------------------------------------------------- start-up check


def broken(tmp_path: Path, change) -> Path:
    directory = tmp_path / "templates"
    shutil.copytree(TEMPLATE_DIR, directory)
    path = directory / "hi.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return directory


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d["templates"].pop("ask_day"), "ask_day is missing"),
        (lambda d: d["templates"].update(ask_day="{day}"), "wrong slots"),
        (lambda d: d["templates"].update(ask_day="Which day?"), "script"),
        (lambda d: d["words"]["fix"].pop("cancel"), "word list fix"),
        (lambda d: d["words"]["payment"].pop("cod"), "word list payment"),
        (lambda d: d["words"]["items"].update(more="और"), "word list items"),
        (lambda d: d.pop("words"), "missing or incomplete"),
    ],
)
def test_start_up_fails_on_a_bad_catalogue(tmp_path, change, message):
    with pytest.raises(ConfigError, match=message):
        Catalogue.load(broken(tmp_path, change))


def test_start_up_fails_without_a_language_file(tmp_path):
    directory = broken(tmp_path, lambda d: None)
    (directory / "ta.yaml").unlink()
    with pytest.raises(ConfigError, match="ta.yaml"):
        Catalogue.load(directory)


def test_the_review_list_is_complete():
    """docs/wording-review.md must show every string a customer can get."""
    review = (Path(__file__).resolve().parents[2] / "docs" / "wording-review.md").read_text(encoding="utf-8")
    for language in Language:
        words = CATALOGUE.words[language]
        strings = [*CATALOGUE.templates[language].values(), *words.weekdays, *words.months]
        strings += [w for table in words.tables.values() for w in table.values()]
        for text in strings:
            assert text.replace("\n", "<br>") in review, text


def test_braces_in_a_name_do_not_block_the_opener():
    """Item and brand names come from the TMS; "{2 pack}" is not a slot left unfilled."""
    message = compose("opener.general", Language.EN, items=(("Socks {2 pack}", 1),), brand="Plum {x}")
    assert message.blocked is None
    assert "Socks (2 pack)" in message.body and "Plum (x)" in message.body
