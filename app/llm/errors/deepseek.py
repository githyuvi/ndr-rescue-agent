"""DeepSeek's errors through the OpenAI SDK, and its finish reasons."""

from typing import Any

import openai

from app.llm.types import ProviderErrorKind


class DeepSeekErrors:
    def from_exception(self, exc: Exception) -> ProviderErrorKind | None:
        if isinstance(exc, openai.APITimeoutError):
            return "timeout"
        if isinstance(exc, openai.RateLimitError | openai.APIConnectionError | openai.InternalServerError):
            return "transient"
        if isinstance(exc, openai.APIStatusError):
            # 400, 401, 402 (no balance), 404, 422: the next call would fail the same way
            retryable = exc.status_code in (408, 409) or exc.status_code >= 500
            return "transient" if retryable else "misconfigured"
        if isinstance(exc, openai.OpenAIError):
            return "transient"
        return None

    def from_response(self, response: Any, text: str) -> ProviderErrorKind | None:
        reason = response.choices[0].finish_reason
        if reason == "length":
            return "truncated"
        if reason == "content_filter":
            return "refused"
        if reason == "insufficient_system_resource":
            return "transient"
        return None if text else "empty"  # DeepSeek's signal for output that was not JSON
