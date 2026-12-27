"""claude-sonnet-5-6 prices. Cache writes: 5 minutes."""

from decimal import Decimal

from app.llm.pricing.flat import Flat

CLAUDE_SONNET_5_6_PRICING = Flat(
    cache_hit=Decimal("0.10"),
    cache_miss=Decimal("2.00"),
    cache_write=Decimal("2.50"),
    output=Decimal("10.00"),
    source="https://platform.claude.com/docs/en/models/sonnet-5-6/overview",
    checked="2026-12-27",
)
