"""Gemini through the google-genai Interactions API, the alternative provider (LLD 06 §3.6).

Written against google-genai 3.12 and the Gemini docs of 2026-12-24. Never run against the real API
(no key). ``store=False`` because stored interactions are otherwise kept by Google for days.
"""

from time import monotonic
from typing import Any

from google import genai
from google.genai import types

# The Interactions error classes have no public import path in google-genai 3.12.
from google.genai._interactions import APIConnectionError, APIError, APIStatusError, APITimeoutError
from pydantic import SecretStr

from app.understanding.providers.base import ProviderError, ProviderResult

# Thinking cannot be turned off on gemini-3.8-flash, and its tokens count against the output cap.
THINKING_LEVEL = "low"
MAX_OUTPUT_TOKENS = 2048


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Nullable enums as ``anyOf``: a null inside an enum is outside Gemini's documented subset."""
    properties = {}
    for name, spec in schema["properties"].items():
        if None in spec.get("enum", ()):
            values = [v for v in spec["enum"] if v is not None]
            spec = {"anyOf": [{"type": "string", "enum": values}, {"type": "null"}]}
        properties[name] = spec
    return {**schema, "properties": properties}


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: SecretStr, model: str = "gemini-3.8-flash", *, client: Any = None) -> None:
        self.model = model
        self._client = client or genai.Client(
            api_key=api_key.get_secret_value(),
            vertexai=False,
            # attempts counts the first request, so 1 means no SDK retries
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
        )

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        started = monotonic()
        try:
            response = await self._client.aio.interactions.create(
                model=self.model,
                input=user,
                system_instruction=system,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": _gemini_schema(schema),
                },
                generation_config={"thinking_level": THINKING_LEVEL, "max_output_tokens": MAX_OUTPUT_TOKENS},
                store=False,
                automatic_continuation=False,
                timeout=timeout_s,
            )
        except APITimeoutError:
            raise ProviderError("timeout") from None
        except APIConnectionError:
            raise ProviderError("transient") from None
        except APIStatusError as exc:
            status = exc.status_code or 0
            retryable = status in (408, 409, 429) or status >= 500
            raise ProviderError("transient" if retryable else "misconfigured") from None
        except APIError:
            raise ProviderError("transient") from None

        text = (response.output_text or "").strip()
        usage = response.usage
        result = ProviderResult(
            text=text,
            model=str(response.model or self.model),
            input_tokens=getattr(usage, "total_input_tokens", 0) or 0,
            output_tokens=(getattr(usage, "total_output_tokens", 0) or 0)
            + (getattr(usage, "total_thought_tokens", 0) or 0),
            cache_read_tokens=getattr(usage, "total_cached_tokens", 0) or 0,
            cache_write_tokens=0,
            latency_ms=int((monotonic() - started) * 1000),
            request_id=response.id or None,
        )
        if response.status == "incomplete":
            raise ProviderError("truncated", usage=result)
        if response.status == "failed":
            raise ProviderError("refused", usage=result)
        if response.status != "completed":
            raise ProviderError("transient", usage=result)
        if not text:
            raise ProviderError("empty", usage=result)
        return result
