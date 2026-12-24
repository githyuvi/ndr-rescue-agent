"""Reads the token counts from a model's response."""

from typing import Any, Protocol

from app.llm.types import Usage


class UsageReader(Protocol):
    def read(self, response: Any) -> Usage: ...
