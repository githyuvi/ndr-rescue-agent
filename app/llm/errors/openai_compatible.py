"""Errors of OpenAI and of APIs that copy it, through the OpenAI SDK."""

from typing import Any

import openai

from app.llm.errors.deepseek import DeepSeekErrors
from app.llm.types import ProviderErrorKind


class OpenAICompatibleErrors(DeepSeekErrors):
    """The exceptions are the SDK's, as for DeepSeek. Quota and refusals differ."""

    def from_exception(self, exc: Exception) -> ProviderErrorKind | None:
        if isinstance(exc, openai.RateLimitError) and exc.code == "insufficient_quota":
            return "misconfigured"  # no credit left: waiting does not help
        return super().from_exception(exc)

    def from_response(self, response: Any, text: str) -> ProviderErrorKind | None:
        choice = response.choices[0]
        if getattr(choice.message, "refusal", None) or choice.finish_reason == "content_filter":
            return "refused"
        if choice.finish_reason == "length":
            return "truncated"
        return None if text else "empty"
