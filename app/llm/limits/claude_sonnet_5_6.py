"""claude-sonnet-5-6 limits. The concurrency depends on the account's tier and is not published as such."""

from app.llm.limits.base import Limits

CLAUDE_SONNET_5_6_LIMITS = Limits(
    concurrency=None,
    context_tokens=1_000_000,
    max_output_tokens=128_000,
    source="https://platform.claude.com/docs/en/models/sonnet-5-6/overview",
    checked="2026-12-27",
)
