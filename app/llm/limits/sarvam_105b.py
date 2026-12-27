"""sarvam-105b-conversations limits. No output limit and no concurrency is published."""

from app.llm.limits.base import Limits

SARVAM_105B_LIMITS = Limits(
    concurrency=None,
    context_tokens=32_000,
    max_output_tokens=None,
    source="https://docs.sarvam.ai/api/getting-started/models",
    checked="2026-12-27",
)
