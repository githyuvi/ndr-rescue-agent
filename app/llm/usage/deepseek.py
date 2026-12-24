"""DeepSeek's ``usage`` object. The cache hits are part of ``prompt_tokens``."""

from typing import Any

from app.llm.types import Usage


class DeepSeekUsage:
    def read(self, response: Any) -> Usage:
        usage = response.usage
        return Usage(
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cache_read_tokens=getattr(usage, "prompt_cache_hit_tokens", 0) or 0,
        )
