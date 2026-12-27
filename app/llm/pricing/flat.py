"""Token prices that are the same all day, with a price for writing to the prompt cache."""

from dataclasses import dataclass
from decimal import Decimal

from app.llm.types import CostRange, Usage

_MILLION = Decimal(1_000_000)
_EIGHT_PLACES = Decimal("0.00000001")


@dataclass(frozen=True)
class Flat:
    """US dollars per million tokens. The range of a call has two equal ends."""

    cache_hit: Decimal
    cache_miss: Decimal
    cache_write: Decimal
    output: Decimal
    source: str
    checked: str

    def cost(self, usage: Usage) -> CostRange:
        hits = min(usage.cache_read_tokens, usage.input_tokens)
        writes = min(usage.cache_write_tokens, usage.input_tokens - hits)
        misses = usage.input_tokens - hits - writes
        amount = (
            hits * self.cache_hit
            + misses * self.cache_miss
            + writes * self.cache_write
            + usage.output_tokens * self.output
        )
        cost = (amount / _MILLION).quantize(_EIGHT_PLACES)
        return CostRange(cost, cost)
