"""DeepSeek through its OpenAI-compatible API, the default provider (LLD 06 §3.6, DEV-008).

Checked against api-docs.deepseek.com on 2026-12-24: model ``deepseek-flash``, JSON mode, thinking
enabled by default and switched off with ``extra_body={"thinking": {"type": "disabled"}}``.
"""

from time import monotonic
from typing import Any

import openai
from pydantic import SecretStr

from app.understanding.providers.base import ProviderError, ProviderResult

BASE_URL = "https://api.deepseek.com"
MAX_OUTPUT_TOKENS = 400


class DeepSeekProvider:
    name = "deepseek"

    def __init__(self, api_key: SecretStr, model: str = "deepseek-flash", *, client: Any = None) -> None:
        self.model = model
        self._client = client or openai.AsyncOpenAI(
            api_key=api_key.get_secret_value(), base_url=BASE_URL, max_retries=0, timeout=10.0
        )

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], timeout_s: float
    ) -> ProviderResult:
        """``schema`` is not sent: JSON mode cannot enforce it, so the system prompt spells it out."""
        started = monotonic()
        try:
            response = await self._client.with_options(timeout=timeout_s).chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": system},  # static: the cached prefix
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
                max_tokens=MAX_OUTPUT_TOKENS,
                temperature=0,
                extra_body={"thinking": {"type": "disabled"}},
            )
        except openai.APITimeoutError:
            raise ProviderError("timeout") from None
        except (openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError):
            raise ProviderError("transient") from None
        except openai.APIStatusError as exc:
            # 400, 401, 402 (no balance), 404, 422: the next call would fail the same way
            retryable = exc.status_code in (408, 409) or exc.status_code >= 500
            raise ProviderError("transient" if retryable else "misconfigured") from None
        except openai.OpenAIError:
            raise ProviderError("transient") from None

        if not response.choices:
            raise ProviderError("empty")
        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        usage = response.usage
        result = ProviderResult(
            text=text,
            model=response.model,
            input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage, "completion_tokens", 0) or 0,
            cache_read_tokens=getattr(usage, "prompt_cache_hit_tokens", 0) or 0,
            cache_write_tokens=0,
            latency_ms=int((monotonic() - started) * 1000),
            request_id=response.id,
        )
        if choice.finish_reason == "length":
            raise ProviderError("truncated", usage=result)
        if choice.finish_reason == "content_filter":
            raise ProviderError("refused", usage=result)
        if choice.finish_reason == "insufficient_system_resource":
            raise ProviderError("transient", usage=result)
        if not text:  # DeepSeek's signal for output that was not JSON
            raise ProviderError("empty", usage=result)
        return result
