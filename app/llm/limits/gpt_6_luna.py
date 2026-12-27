"""gpt-6-luna limits. The concurrency depends on the account's tier and is not published as such."""

from app.llm.limits.base import Limits

GPT_6_LUNA_LIMITS = Limits(
    concurrency=None,
    context_tokens=1_050_000,
    max_output_tokens=128_000,
    source="https://developers.openai.com/api/docs/models/gpt-6-luna",
    checked="2026-12-27",
)
