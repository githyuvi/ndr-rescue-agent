"""``usage`` of OpenAI and Sarvam. The cached tokens are part of ``prompt_tokens``, and the details are
missing when nothing was cached."""

from typing import Any

from app.llm.types import Usage


class OpenAICompatibleUsage:
    def read(self, response: Any) -> Usage:
        usage = response.usage
        details = getattr(usage, "prompt_tokens_details", None)
        return Usage(
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,  # reasoning included
            cache_read_tokens=getattr(details, "cached_tokens", 0) or 0,
            cache_write_tokens=getattr(details, "cache_write_tokens", 0) or 0,
        )
