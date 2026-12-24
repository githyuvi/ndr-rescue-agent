"""What a chat channel allows (LLD 09 §1.1).

In core, not in app.channels, so that the pure decision code can read them (TurnContext.caps).
"""

from dataclasses import dataclass
from datetime import timedelta

from app.core.records import DeliveryStatus


@dataclass(frozen=True)
class ChannelCapabilities:
    can_initiate: bool  # may the business send the first message unprompted?
    session_window: timedelta | None  # free text only within this time after the customer's last message
    supports_templates: bool  # sends pre-approved templates by name
    delivery_receipts: frozenset[DeliveryStatus]
    max_text_chars: int
    pickup_delivery: bool  # replies are collected by a caller instead of pushed (eval)
