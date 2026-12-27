"""One model, ready to call: its modules put together."""

from dataclasses import dataclass
from time import monotonic
from typing import Any, Protocol

from pydantic import SecretStr

from app.llm.completion.base import Completion
from app.llm.errors.base import ErrorMap
from app.llm.limits.base import Limits
from app.llm.pricing.base import Pricing
from app.llm.prompts.base import Prompt
from app.llm.rate_limit import RateLimited, RateLimiter
from app.llm.retry.base import RetryPolicy
from app.llm.types import ProviderError, ProviderResult
from app.llm.usage.base import UsageReader


@dataclass(frozen=True)
class ModelSpec:
    """Every feature a model needs. No field has a default: a model cannot be half integrated."""

    id: str  # what LLM_MODEL names
    api_model: str  # what the provider is asked for; several ids may share one, with other settings
    provider: str
    key_setting: str  # the field of Settings that holds this provider's key
    completion: Completion
    usage: UsageReader
    errors: ErrorMap
    retry: RetryPolicy
    prompt: Prompt  # to understand a customer message
    reason_prompt: Prompt  # to read an unfamiliar reason code
    limits: Limits
    pricing: Pricing


class LlmProvider(Protocol):
    name: str
    model: str
    spec: ModelSpec

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        """One request, no retries (the gateway retries). Raises ProviderError."""
        ...


def _retry_after(exc: Exception) -> float | None:
    """Seconds named by the Retry-After header of a 429 (a count; the date form is ignored)."""
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) != 429:
        return None
    try:
        seconds = float(response.headers.get("retry-after"))
    except (AttributeError, TypeError, ValueError):
        return None
    return seconds if 0 <= seconds < float("inf") else None


class LlmClient:
    def __init__(
        self, spec: ModelSpec, api_key: SecretStr, *, client: Any = None, limiter: RateLimiter | None = None
    ) -> None:
        self.spec = spec
        self.name, self.model = spec.provider, spec.id
        self._client = client or spec.completion.connect(api_key)
        rpm = spec.limits.requests_per_minute
        self._limiter = limiter or (RateLimiter(rpm) if rpm else None)

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        spec = self.spec
        if self._limiter:
            try:
                await self._limiter.acquire(timeout_s)  # the wait is part of the call's time
            except RateLimited:
                raise ProviderError("timeout") from None
        started = monotonic()
        try:
            response = await spec.completion.send(
                self._client,
                model=spec.api_model,
                system=system,
                user=user,
                schema=schema,
                timeout_s=timeout_s,
            )
        except Exception as exc:
            kind = spec.errors.from_exception(exc)
            if kind is None:
                raise
            raise ProviderError(kind, retry_after_s=_retry_after(exc)) from None

        text = spec.completion.text(response)
        if text is None:
            raise ProviderError("empty")
        usage = spec.usage.read(response)
        result = ProviderResult(
            text=text,
            model=spec.completion.model_of(response),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=usage.cache_read_tokens,
            latency_ms=int((monotonic() - started) * 1000),
            request_id=spec.completion.request_id(response),
            cache_write_tokens=usage.cache_write_tokens,
        )
        if problem := spec.errors.from_response(response, text):
            raise ProviderError(problem, usage=result)
        return result
