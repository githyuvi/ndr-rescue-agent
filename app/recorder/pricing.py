"""The price of an LLM call in INR (LLD 01 section 3.5)."""

from decimal import Decimal

_MILLION = Decimal(1_000_000)
_FOUR_PLACES = Decimal("0.0001")


def llm_cost_inr(
    *,
    input_tokens: int,
    output_tokens: int,
    cache_hit_tokens: int,
    input_price: Decimal | None,
    cached_input_price: Decimal | None,
    output_price: Decimal | None,
) -> Decimal | None:
    """Prices are per million tokens. ``input_tokens`` includes the cache hits.

    None while the input or output price is unset. An unset cached price charges hits in full.
    """
    if input_price is None or output_price is None:
        return None
    hits = min(cache_hit_tokens, input_tokens)
    cached = input_price if cached_input_price is None else cached_input_price
    total = (input_tokens - hits) * input_price + hits * cached + output_tokens * output_price
    return (total / _MILLION).quantize(_FOUR_PLACES)
