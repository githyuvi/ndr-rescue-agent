"""deepseek-flash limits."""

from app.llm.limits.base import Limits

DEEPSEEK_FLASH_LIMITS = Limits(
    concurrency=2500,
    context_tokens=1_000_000,
    max_output_tokens=384_000,
    source="https://api-docs.deepseek.com/quick_start/rate_limit",
    checked="2026-12-24",
)
