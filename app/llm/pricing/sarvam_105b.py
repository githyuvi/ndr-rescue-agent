"""sarvam-105b-conversations prices. Sarvam bills in rupees, without GST.

These are introductory prices that the page gives until the end of 2026, and it names no price for
after that: read it again before relying on a cost from 2027.
"""

from decimal import Decimal

from app.llm.pricing.flat import Flat

INR_PER_USD = Decimal("90")  # the rate of SD-49, only to report every model in USD


def _usd(inr: str) -> Decimal:
    return (Decimal(inr) / INR_PER_USD).quantize(Decimal("0.000001"))


SARVAM_105B_PRICING = Flat(
    cache_hit=_usd("0.25"),
    cache_miss=_usd("10"),
    cache_write=_usd("10"),  # no separate price
    output=_usd("25"),
    source="https://docs.sarvam.ai/api/getting-started/pricing",
    checked="2026-12-27",
)
