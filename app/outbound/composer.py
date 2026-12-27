"""The template catalogue and the reply composer (LLD 09 §1.3, §3.1)."""

import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml

from app.core.enums import AlertKind, Language, ReasonCode, Script, Slot, Source, TimelineType
from app.core.errors import ConfigError
from app.core.records import ConversationRef, NewOutbound
from app.core.replies import ReplyKind, ReplySpec, TemplateRef
from app.db.tx import Tx
from app.domain.address import AddressProposal, format_address
from app.outbound.guardrail import MAX_CHARS, Block, Guardrail
from app.recorder.recorder import Recorder
from app.understanding.script import detect_script

log = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "templates"
FALLBACK = "fallback_safe"
TONES = ("neutral", "warm", "formal")
# The TMS sets no limit on these, and a too long opener would be blocked (SD-59).
MAX_ITEMS = 3
MAX_ITEM_CHARS = 60
MAX_ADDRESS_CHARS = 200

_OPENER = ("greeting", "brand", "item")
# Every key the code may ask for, with its slots. Start-up fails if a language differs.
TEMPLATE_PARAMS: dict[str, tuple[str, ...]] = {
    **{f"opener.{code.value}": _OPENER for code in ReasonCode},
    "opener.reschedule": _OPENER,  # a brand that does not allow the reason's own fix (LLD 05 §3.1)
    "opener.general": ("greeting", "brand", "awb", "items", "address", "payment"),  # SD-59
    "reminder": _OPENER,
    "ask_day": (),
    "ask_slot": (),
    "ask_day_invalid": ("day_reason", "dates"),
    "ask_address": (),
    "ask_address_missing": ("missing",),
    "offer_prepaid": (),
    "offer_reattempt": (),
    "offer_address": (),
    "ask_refusal_reason": (),
    "refusal_options": ("options",),
    "ask_order": (),
    "ask_what_wrong": (),
    "ask_whose": (),
    "bad_pincode": ("pincode_reason",),
    "pincode_not_serviceable": (),
    "pincode_check_retry": (),
    "confirm_reattempt": ("date", "slot"),
    "confirm_address": ("address",),
    "confirm_prepaid": (),
    "confirm_cancel": (),
    "booking_confirmed": ("date", "slot"),
    "address_updated": (),
    "prepaid_switched": (),
    "rto_confirmed": (),
    "write_pending_notice": (),
    "decline_discount": (),
    "steer_back": (),
    "no_clear_reason": (),
    "clarify": (),
    "ask_text_only": (),
    "stop_confirm": (),
    "abuse_close": ("ops_contact",),
    "off_topic_close": ("ops_contact",),
    "handover_notice": ("ops_contact",),
    "wrong_number_notice": (),  # to a stranger: it promises nothing (SD-62)
    "booking_stands": ("ops_contact",),
    "rto_override": ("ops_contact",),
    "condolence": ("ops_contact",),  # SD-67
    "received_notice": ("ops_contact",),  # SD-73
    "other_parcel_notice": (),  # SD-75
    "day_not_chosen": (),  # SD-70
    FALLBACK: (),
}

_WORD_KEYS: dict[str, tuple[str, ...]] = {
    "slot": tuple(s.value for s in Slot),
    "greeting": TONES,
    "day_reason": ("past", "beyond_window", "sunday", "slot_passed", "ambiguous", "tms"),
    "pincode_reason": ("too_short", "too_long", "leading_zero", "not_digits", "unknown"),
    "missing": ("line1", "landmark", "pincode"),
    "fix": ("reattempt", "address", "prepaid", "cancel"),
    "payment": ("cod", "prepaid"),
    "items": ("more",),
}

_SCRIPTS = {
    Language.EN: Script.LATIN,
    Language.HINGLISH: Script.LATIN,
    Language.HI: Script.DEVANAGARI,
    Language.TA: Script.TAMIL,
}
_SLOT = re.compile(r"\{([a-z_0-9]*)\}")


@dataclass(frozen=True)
class Words:
    weekdays: tuple[str, ...]
    months: tuple[str, ...]
    tables: Mapping[str, Mapping[str, str]]

    def date(self, value: date) -> str:
        return f"{self.weekdays[value.weekday()]}, {value.day} {self.months[value.month - 1]}"


@dataclass(frozen=True)
class Catalogue:
    templates: Mapping[Language, Mapping[str, str]]
    words: Mapping[Language, Words]

    @classmethod
    def load(cls, directory: Path = TEMPLATE_DIR) -> "Catalogue":
        """The start-up check: every key and word in all 4 languages, with the right slots, in the
        language's own script (SD-30). Raises ConfigError."""
        templates: dict[Language, Mapping[str, str]] = {}
        words: dict[Language, Words] = {}
        for language in Language:
            name = f"{language.value}.yaml"
            try:
                raw = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
                texts, lists = dict(raw["templates"]), raw["words"]
                words[language] = Words(
                    tuple(lists["weekdays"]),
                    tuple(lists["months"]),
                    {table: dict(lists[table]) for table in _WORD_KEYS},
                )
            except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
                raise ConfigError(f"template file {name} is missing or incomplete") from None
            _check(name, language, texts, words[language])
            templates[language] = texts
        return cls(templates, words)


def _check(name: str, language: Language, texts: dict[str, str], words: Words) -> None:
    for key, params in TEMPLATE_PARAMS.items():
        text = texts.get(key)
        if not isinstance(text, str) or not text.strip():
            raise ConfigError(f"{name}: template {key} is missing")
        if set(_SLOT.findall(text)) != set(params):
            raise ConfigError(f"{name}: template {key} has the wrong slots")
    if len(words.weekdays) != 7 or len(words.months) != 12:
        raise ConfigError(f"{name}: weekdays or months are incomplete")
    for table, keys in _WORD_KEYS.items():
        if set(words.tables[table]) != set(keys):
            raise ConfigError(f"{name}: word list {table} is incomplete")
    if _SLOT.findall(str(words.tables["items"]["more"])) != ["count"]:
        raise ConfigError(f"{name}: word list items has the wrong slots")
    strings = [*texts.values(), *words.weekdays, *words.months]
    strings += [word for table in words.tables.values() for word in table.values()]
    for text in strings:
        if detect_script(_SLOT.sub(" ", text)) is not _SCRIPTS[language]:
            raise ConfigError(f"{name}: text is not in the language's script")


@dataclass(frozen=True)
class ComposeContext:
    brand: str
    item: str
    ops_contact: str
    max_text_chars: int = MAX_CHARS  # of the conversation's channel (gate.capabilities)


@dataclass(frozen=True)
class ComposedMessage:
    body: str  # the final text, stored in message.text
    template_keys: tuple[str, ...]
    language: Language
    params: tuple[str, ...] = ()  # slot values, only for a message made of one template
    blocked: Block | None = None  # set when the guardrail replaced the text with fallback_safe

    def outbound(
        self, *, message_id: str, conversation_id: str, channel: str, kind: ReplyKind
    ) -> NewOutbound:
        """The queued row. The STOP confirmation is a ``system`` message, so that it also goes out
        during a takeover (SD-32)."""
        content: dict[str, Any] = {"templates": list(self.template_keys)}
        if len(self.template_keys) == 1:
            content["params"] = list(self.params)
        return NewOutbound(
            id=message_id,
            conversation_id=conversation_id,
            channel=channel,
            author="system" if kind == "stop_confirm" else "agent",
            kind=kind,
            text=self.body,
            content=content,
            language=self.language,
        )


class ReplyComposer:
    def __init__(self, catalogue: Catalogue | None = None, guardrail: Guardrail | None = None) -> None:
        self._catalogue = catalogue or Catalogue.load()
        self._guardrail = guardrail or Guardrail()

    def compose(
        self, spec: ReplySpec, *, language: Language, tone: str, ctx: ComposeContext
    ) -> ComposedMessage:
        """A missing value or unknown key raises KeyError: that is a bug, and tests catch it."""
        texts = self._catalogue.templates[language]
        parts, keys, params = [], [], []
        for ref in spec.parts:
            values = self._values(ref, language, tone, ctx)
            parts.append(texts[ref.key].format_map(values))
            keys.append(ref.key)
            params = [values[name] for name in TEMPLATE_PARAMS[ref.key]]
        body = "\n\n".join(parts)
        result = self._guardrail.check(body, language, reviewed_template=True, max_chars=ctx.max_text_chars)
        if isinstance(result, Block):
            log.error("composer.guardrail_block", extra={"code": result.reason})
            return ComposedMessage(texts[FALLBACK], (FALLBACK,), language, blocked=result)
        if len(keys) != 1:
            params = []
        return ComposedMessage(body, tuple(keys), language, params=tuple(params))

    def _values(self, ref: TemplateRef, language: Language, tone: str, ctx: ComposeContext) -> dict[str, str]:
        words = self._catalogue.words[language]
        values: dict[str, Any] = {
            "greeting": tone if tone in TONES else "neutral",
            "brand": ctx.brand,
            "item": ctx.item,
            "ops_contact": ctx.ops_contact,
            **ref.values,
        }
        return {name: _localise(name, values[name], language, words) for name in TEMPLATE_PARAMS[ref.key]}


def _localise(name: str, value: Any, language: Language, words: Words) -> str:
    match name:
        case "greeting" | "slot" | "day_reason" | "pincode_reason":
            return words.tables[name][str(value)]
        case "date":
            return words.date(value)
        case "dates":
            return "; ".join(words.date(d) for d in value)
        case "missing":
            return ", ".join(words.tables["missing"][v] for v in _items(value))
        case "options":
            return "\n".join(f"• {words.tables['fix'][v]}" for v in _items(value))
        case "address":
            if isinstance(value, AddressProposal):
                return _literal(format_address(value, language))
            return _literal(_clip(value, MAX_ADDRESS_CHARS))
        case "items":
            return _order_items(value, words)
        case "payment":
            return _payment(value, words)
        case "item" | "brand":
            return _literal(str(value))
    return str(value)


def _literal(text: str) -> str:
    """Text from the TMS or the customer with braces, which would read as a slot left unfilled."""
    return text.replace("{", "(").replace("}", ")")


def _clip(value: Any, limit: int) -> str:
    """One line of at most ``limit`` characters."""
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _order_items(items: Sequence[tuple[str, int]], words: Words) -> str:
    shown = [f"{_literal(_clip(name, MAX_ITEM_CHARS))} × {qty}" for name, qty in items[:MAX_ITEMS]]
    if left := len(items) - len(shown):
        shown.append(words.tables["items"]["more"].format(count=left))
    return ", ".join(shown) or "—"


def _payment(value: tuple[str, Decimal | None], words: Words) -> str:
    """Every mode but COD is paid online. The amount matters only when it is due in cash."""
    mode, amount = value
    if mode != "COD":
        return words.tables["payment"]["prepaid"]
    due = "" if amount is None else f", ₹{amount:.2f}".removesuffix(".00")
    return words.tables["payment"]["cod"] + due


def _items(value: Sequence[str] | str) -> Sequence[str]:
    return (value,) if isinstance(value, str) else value


async def record_guardrail_trip(recorder: Recorder, tx: Tx, ref: ConversationRef, block: Block) -> None:
    """For a composed message with ``blocked`` set: timeline and alert, in the turn's transaction."""
    await recorder.timeline(
        tx,
        tenant_ref=ref.tenant_ref,
        awb=ref.awb,
        ndr_id=ref.ndr_id,
        conversation_id=ref.conversation_id,
        type=TimelineType.GUARDRAIL_TRIPPED,
        source=Source.AGENT,
        details={"reason": block.reason},
    )
    await recorder.raise_alert(
        tx, AlertKind.GUARDRAIL_TEMPLATE_BLOCK, {"conversation_id": ref.conversation_id}
    )
