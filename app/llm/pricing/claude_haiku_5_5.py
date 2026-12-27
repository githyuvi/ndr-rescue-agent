"""claude-haiku-5-5 prices for prompts up to 100,000 tokens. Cache writes: 5 minutes."""

from decimal import Decimal

from app.llm.pricing.flat import Flat

CLAUDE_HAIKU_5_5_PRICING = Flat(
    cache_hit=Decimal("0.01"),
    cache_miss=Decimal("0.10"),
    cache_write=Decimal("0.125"),
    output=Decimal("0.50"),
    source="https://platform.claude.com/docs/en/models/haiku-5-5/overview",
    checked="2026-12-27",
)
