"""What a turn asks to be said (LLD 05 §1.4, 09 §1.3). Keys and values only: the wording is in
app/outbound/templates. In core so that the pure decision code can build them.

``values`` hold data, not text: the composer writes dates, slots and codes in the reply language.
brand, item and ops_contact come from the compose context and need not be given.

    ask_day_invalid   day_reason: past|beyond_window|sunday|slot_passed|ambiguous|tms
                      dates: sequence of date
    ask_address_missing   missing: sequence of line1|landmark|pincode
    refusal_options   options: sequence of reattempt|address|prepaid|cancel
    bad_pincode       pincode_reason: too_short|too_long|leading_zero|not_digits|unknown
    confirm_reattempt, booking_confirmed   date: date, slot: Slot
    confirm_address   address: AddressProposal or an already formatted str
    opener.general    awb: str; items: sequence of (name, quantity); address: str without the house
                      number; payment: (payment mode, COD amount or None)
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

ReplyKind = Literal["reply", "opener", "reminder", "stop_confirm", "handover"]


@dataclass(frozen=True)
class TemplateRef:
    key: str
    values: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReplySpec:
    parts: tuple[TemplateRef, ...]  # joined into one message
    kind: ReplyKind = "reply"
