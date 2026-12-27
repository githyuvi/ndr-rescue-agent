"""A model's published limits. Declared for reference and capacity planning; nothing enforces them yet."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    concurrency: int | None  # requests in flight, per account; None: not published
    context_tokens: int
    max_output_tokens: int | None
    source: str
    checked: str  # date
