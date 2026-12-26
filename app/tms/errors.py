"""Errors of the TMS client (LLD 02 section 2.1).

None of them carries a key, a request, a response body or a TMS message: only codes and numbers.
"""

from typing import ClassVar

from app.core.errors import AppError


class TmsError(Exception):
    code: ClassVar[str] = "TMS_ERROR"


class TmsUnavailable(TmsError):
    """5xx or a network failure, after the read retries."""

    code = "TMS_UNAVAILABLE"


class TmsTransient(TmsError):
    """One write attempt hit a 5xx, a timeout or a connection error: the outcome is unknown."""

    code = "TMS_TRANSIENT"


class TmsRateLimited(TmsError):
    code = "TMS_RATE_LIMITED"

    def __init__(self, retry_after_s: float) -> None:
        super().__init__(f"rate limited, retry after {retry_after_s:.0f} s")
        self.retry_after_s = retry_after_s


class TmsDeadline(TmsError):
    """Waiting for a slot or a backoff would pass the deadline. For a write: nothing was sent."""

    code = "TMS_DEADLINE"


class TmsNoSlot(TmsDeadline):
    """No rate-limit slot before the deadline, or the key is blocked by a 429: nothing was sent."""

    code = "TMS_NO_SLOT"


class TmsRejected(TmsError):
    """409 or 422: the write was definitely not applied."""

    code = "TMS_REJECTED"

    def __init__(self, http_status: int, tms_code: str) -> None:
        super().__init__(f"rejected: {http_status} {tms_code}")
        self.http_status = http_status
        self.tms_code = tms_code


class TmsAuthError(TmsError):
    code = "TMS_AUTH"


class TmsNotFound(TmsError):
    code = "TMS_NOT_FOUND"


class TmsClientError(TmsError):
    """Any other status that is not a success."""

    code = "TMS_CLIENT_ERROR"

    def __init__(self, http_status: int, tms_code: str | None) -> None:
        super().__init__(f"client error: {http_status} {tms_code or ''}".rstrip())
        self.http_status = http_status
        self.tms_code = tms_code


class TmsProtocolError(TmsError):
    """A 2xx body that does not fit its model."""

    code = "TMS_PROTOCOL"


class EvalSessionExpired(AppError):
    """The grader's key is no longer in memory (a restart, or it was released)."""

    code: ClassVar[str] = "EVAL_SESSION_EXPIRED"
    http_status: ClassVar[int] = 409
