"""Base application error (LLD README section 3)."""

from typing import Any, ClassVar


class AppError(Exception):
    code: ClassVar[str] = "INTERNAL"  # UPPER_SNAKE, sent in the error envelope
    http_status: ClassVar[int] = 500

    def __init__(self, message: str = "", **fields: str | int) -> None:
        super().__init__(message)
        self.message = message
        self.fields = fields

    def to_envelope(self) -> dict[str, Any]:
        """``{"error": {"code", "message", "fields"?}}``."""
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.fields:
            error["fields"] = dict(self.fields)
        return {"error": error}


class ConfigError(AppError):
    """A required setting is missing or invalid. The message names the variable, never its value."""

    code: ClassVar[str] = "CONFIG_INVALID"
