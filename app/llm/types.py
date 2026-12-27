"""The values every model module shares. No SDK, database or settings imports."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

ProviderErrorKind = Literal["timeout", "transient", "refused", "truncated", "empty", "misconfigured"]


@dataclass(frozen=True)
class Usage:
    """Token counts of one billed call."""

    input_tokens: int  # includes the cache hits
    output_tokens: int  # includes reasoning tokens, which are billed as output
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0  # also part of input_tokens


@dataclass(frozen=True)
class CostRange:
    """What a call cost in US dollars, from the lower to the upper limit. Equal for a fixed price."""

    low: Decimal
    high: Decimal

    def __post_init__(self) -> None:
        if not 0 <= self.low <= self.high:
            raise ValueError("a cost range needs 0 <= low <= high")


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str
    input_tokens: int  # includes the cache hits
    output_tokens: int
    cache_read_tokens: int
    latency_ms: int
    request_id: str | None
    cache_write_tokens: int = 0

    @property
    def usage(self) -> Usage:
        return Usage(self.input_tokens, self.output_tokens, self.cache_read_tokens, self.cache_write_tokens)


class ProviderError(Exception):
    """Carries no provider message: those can quote the request.

    ``usage`` is set when the provider answered, and therefore billed, but the answer is unusable.
    """

    def __init__(
        self,
        kind: ProviderErrorKind,
        *,
        usage: ProviderResult | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(kind)
        self.kind: ProviderErrorKind = kind
        self.usage = usage
        self.retry_after_s = retry_after_s  # from a 429's Retry-After header, in seconds
