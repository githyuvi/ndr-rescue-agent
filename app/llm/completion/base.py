"""Sends one request to a model. Builds the request and reads the answer, nothing else."""

from typing import Any, Protocol

from pydantic import SecretStr


class Completion(Protocol):
    def connect(self, api_key: SecretStr) -> Any:
        """The SDK client. It must not retry by itself (the gateway does)."""
        ...

    async def send(
        self, client: Any, *, model: str, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> Any:
        """The raw response. SDK exceptions pass through to the errors module."""
        ...

    def text(self, response: Any) -> str | None:
        """The answer, or None if the response holds no answer at all."""
        ...

    def model_of(self, response: Any) -> str: ...

    def request_id(self, response: Any) -> str | None: ...
