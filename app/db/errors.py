"""Database errors (LLD 01 section 4)."""

from typing import ClassVar

from app.core.errors import AppError


class DatabaseUnavailable(AppError):
    code: ClassVar[str] = "DB_UNAVAILABLE"
    http_status: ClassVar[int] = 503


class NotFound(AppError):
    code: ClassVar[str] = "NOT_FOUND"
    http_status: ClassVar[int] = 404


class FencingLost(AppError):
    """The lease moved on: the caller must roll back and decide again."""

    code: ClassVar[str] = "FENCING_LOST"
    http_status: ClassVar[int] = 409
