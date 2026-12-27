"""Anthropic's Messages API, with a JSON schema that the API enforces.

Checked against platform.claude.com on 2026-12-27. No sampling parameters: these models reject them.
The system prompt carries ``cache_control``, because caching is not automatic here.
"""

from typing import Any

import anthropic
from pydantic import SecretStr

BASE_URL = "https://api.anthropic.com"


def claude_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """A nullable enum is written as two branches: later Claude models accept no other form."""
    properties = {}
    for name, rule in schema["properties"].items():
        if "enum" in rule and isinstance(rule.get("type"), list):
            kind = next(t for t in rule["type"] if t != "null")
            values = [v for v in rule["enum"] if v is not None]
            rule = {"anyOf": [{"type": kind, "enum": values}, {"type": "null"}]}
        properties[name] = rule
    return schema | {"properties": properties}


class ClaudeMessages:
    def __init__(self, *, max_tokens: int, effort: str, thinking: bool) -> None:
        """``thinking=False`` turns it off. A model that always thinks must be given True."""
        self.max_tokens, self.effort, self.thinking = max_tokens, effort, thinking

    def connect(self, api_key: SecretStr) -> Any:
        return anthropic.AsyncAnthropic(
            api_key=api_key.get_secret_value(), base_url=BASE_URL, max_retries=0, timeout=10.0
        )

    async def send(
        self, client: Any, *, model: str, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> Any:
        off = {} if self.thinking else {"thinking": {"type": "disabled"}}
        return await client.with_options(timeout=timeout_s).messages.create(
            model=model,
            max_tokens=self.max_tokens,  # reasoning counts towards it
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={
                "format": {"type": "json_schema", "schema": claude_schema(schema)},
                "effort": self.effort,
            },
            **off,
        )

    def text(self, response: Any) -> str | None:
        """Never None: a refusal has no text block, and the errors module has to see its stop reason."""
        return "".join(block.text for block in response.content if block.type == "text").strip()

    def model_of(self, response: Any) -> str:
        return response.model

    def request_id(self, response: Any) -> str | None:
        return response.id
