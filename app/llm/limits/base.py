"""A model's published limits. Declared for reference and capacity planning; nothing enforces them yet."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    concurrency: int  # requests in flight, per account
    context_tokens: int
    max_output_tokens: int
    source: str
    checked: str  # date
