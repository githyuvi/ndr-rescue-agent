"""gpt-6-luna prices, standard tier, prompts up to 272,000 tokens."""

from decimal import Decimal

from app.llm.pricing.flat import Flat

GPT_6_LUNA_PRICING = Flat(
    cache_hit=Decimal("0.01"),
    cache_miss=Decimal("0.10"),
    cache_write=Decimal("0.125"),
    output=Decimal("0.50"),
    source="https://developers.openai.com/api/docs/models/gpt-6-luna",
    checked="2026-12-27",
)
