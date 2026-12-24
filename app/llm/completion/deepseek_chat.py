"""DeepSeek's OpenAI-compatible chat completions, in JSON mode with thinking off (DEV-008).

Checked against api-docs.deepseek.com on 2026-12-24.
"""

from typing import Any

import openai
from pydantic import SecretStr

BASE_URL = "https://api.deepseek.com"


class DeepSeekChat:
    def __init__(self, *, max_tokens: int) -> None:
        self.max_tokens = max_tokens

    def connect(self, api_key: SecretStr) -> Any:
        return openai.AsyncOpenAI(
            api_key=api_key.get_secret_value(), base_url=BASE_URL, max_retries=0, timeout=10.0
        )

    async def send(
        self, client: Any, *, model: str, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> Any:
        """``schema`` is not sent: JSON mode cannot enforce it, so the system prompt spells it out."""
        return await client.with_options(timeout=timeout_s).chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},  # static: the cached prefix
                {"role": "user", "content": user},
            ],
            response_format={"type": "json_object"},
            max_tokens=self.max_tokens,
            temperature=0,
            extra_body={"thinking": {"type": "disabled"}},
        )

    def text(self, response: Any) -> str | None:
        if not response.choices:
            return None
        return (response.choices[0].message.content or "").strip()

    def model_of(self, response: Any) -> str:
        return response.model

    def request_id(self, response: Any) -> str | None:
        return response.id
