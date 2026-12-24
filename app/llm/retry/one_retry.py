"""One immediate retry, except when the next call would fail the same way (LLD 06 §3.5)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class OneRetry:
    call_timeout_s: float
    attempts: int = 2
    min_budget_s: float = 1.0

    def should_retry(self, kind: str) -> bool:
        return kind != "misconfigured"
