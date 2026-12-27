"""Anthropic's errors and stop reasons."""

from typing import Any

import anthropic

from app.llm.types import ProviderErrorKind

# The output stopped before the JSON was whole, or does not match the schema.
_UNFINISHED = ("max_tokens", "model_context_window_exceeded", "schema_enforcement_failed")


class ClaudeErrors:
    def from_exception(self, exc: Exception) -> ProviderErrorKind | None:
        if isinstance(exc, anthropic.APITimeoutError):
            return "timeout"
        if isinstance(exc, anthropic.RateLimitError | anthropic.APIConnectionError):
            return "transient"
        if isinstance(exc, anthropic.APIStatusError):
            # 400 (also: no credit), 401, 403, 404: the next call would fail the same way
            retryable = exc.status_code in (408, 409) or exc.status_code >= 500
            return "transient" if retryable else "misconfigured"
        if isinstance(exc, anthropic.AnthropicError):
            return "transient"
        return None

    def from_response(self, response: Any, text: str) -> ProviderErrorKind | None:
        if response.stop_reason == "refusal":
            return "refused"
        if response.stop_reason in _UNFINISHED:
            return "truncated"
        return None if text else "empty"
