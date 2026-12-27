"""A model's limits. Only ``requests_per_minute`` is enforced (``app/llm/rate_limit.py``)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    concurrency: int | None  # requests in flight, per account; None: not published
    context_tokens: int
    max_output_tokens: int | None
    source: str
    checked: str  # date
    requests_per_minute: int | None = None  # None: no limit known, none enforced
