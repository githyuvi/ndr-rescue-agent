"""Chat completions with a strict JSON schema, for OpenAI and for APIs that copy it (Sarvam).

Checked against developers.openai.com and docs.sarvam.ai on 2026-12-27.
"""

from collections.abc import Mapping
from typing import Any

import openai
from pydantic import SecretStr


class OpenAIChat:
    def __init__(self, *, base_url: str, max_tokens: int, max_tokens_field: str, options: Mapping) -> None:
        """``options`` are sent with every request, such as the temperature."""
        self.base_url, self.max_tokens = base_url, max_tokens
        self.max_tokens_field, self.options = max_tokens_field, dict(options)

    def connect(self, api_key: SecretStr) -> Any:
        return openai.AsyncOpenAI(
            api_key=api_key.get_secret_value(), base_url=self.base_url, max_retries=0, timeout=10.0
        )

    async def send(
        self, client: Any, *, model: str, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> Any:
        return await client.with_options(timeout=timeout_s).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},  # static: the cached prefix
                {"role": "user", "content": user},
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
            **{self.max_tokens_field: self.max_tokens},
            **self.options,
        )

    def text(self, response: Any) -> str | None:
        if not response.choices:
            return None
        return (response.choices[0].message.content or "").strip()

    def model_of(self, response: Any) -> str:
        return response.model

    def request_id(self, response: Any) -> str | None:
        return response.id
