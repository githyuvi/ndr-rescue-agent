"""The LLM provider port (LLD 06 §2). Providers are the only code that imports an LLM SDK."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol

ProviderErrorKind = Literal["timeout", "transient", "refused", "truncated", "empty", "misconfigured"]


@dataclass(frozen=True)
class ProviderResult:
    text: str
    model: str
    input_tokens: int  # includes the cache hits
    output_tokens: int  # includes reasoning tokens, which are billed as output
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: int
    request_id: str | None


class ProviderError(Exception):
    """Carries no provider message: those can quote the request.

    ``usage`` is set when the provider answered, and therefore billed, but the answer is unusable.
    """

    def __init__(self, kind: ProviderErrorKind, *, usage: ProviderResult | None = None) -> None:
        super().__init__(kind)
        self.kind: ProviderErrorKind = kind
        self.usage = usage


class LlmProvider(Protocol):
    name: str
    model: str

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        """One request, no retries (the gateway retries). Raises ProviderError."""
        ...
