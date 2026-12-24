"""How often and how long a model is called for one turn."""

from typing import Protocol

from app.llm.types import ProviderErrorKind


class RetryPolicy(Protocol):
    attempts: int
    call_timeout_s: float
    min_budget_s: float  # no call is started with less than this left

    def should_retry(self, kind: str | ProviderErrorKind) -> bool: ...
