"""Anthropic's ``usage``: ``input_tokens`` holds only the part that was not read from or written to
the cache, so the three are added up."""

from typing import Any

from app.llm.types import Usage


class ClaudeUsage:
    def read(self, response: Any) -> Usage:
        usage = response.usage
        read = getattr(usage, "cache_read_input_tokens", 0) or 0
        written = getattr(usage, "cache_creation_input_tokens", 0) or 0
        return Usage(
            input_tokens=(getattr(usage, "input_tokens", 0) or 0) + read + written,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,  # reasoning included
            cache_read_tokens=read,
            cache_write_tokens=written,
        )
