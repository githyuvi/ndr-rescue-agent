"""Token prices that differ by time of day. The result is always the range: off-peak to peak.

The provider's response does not say which rate applied, so no attempt is made to guess it.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.llm.types import CostRange, Usage

_MILLION = Decimal(1_000_000)
_EIGHT_PLACES = Decimal("0.00000001")


@dataclass(frozen=True)
class Rate:
    """US dollars per million tokens."""

    off_peak: Decimal
    peak: Decimal


@dataclass(frozen=True)
class PeakOffPeak:
    cache_hit: Rate
    cache_miss: Rate
    output: Rate
    source: str
    checked: str

    def cost(self, usage: Usage) -> CostRange:
        hits = min(usage.cache_read_tokens, usage.input_tokens)
        misses = usage.input_tokens - hits

        def total(hit: Decimal, miss: Decimal, out: Decimal) -> Decimal:
            amount = hits * hit + misses * miss + usage.output_tokens * out
            return (amount / _MILLION).quantize(_EIGHT_PLACES)

        return CostRange(
            total(self.cache_hit.off_peak, self.cache_miss.off_peak, self.output.off_peak),
            total(self.cache_hit.peak, self.cache_miss.peak, self.output.peak),
        )
