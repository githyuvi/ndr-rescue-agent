"""Turns a model's failures into our error kinds."""

from typing import Any, Protocol

from app.llm.types import ProviderErrorKind


class ErrorMap(Protocol):
    def from_exception(self, exc: Exception) -> ProviderErrorKind | None:
        """None for an exception that is not the provider's: it is our fault and is raised."""
        ...

    def from_response(self, response: Any, text: str) -> ProviderErrorKind | None:
        """Why an answer that arrived cannot be used, or None."""
        ...
