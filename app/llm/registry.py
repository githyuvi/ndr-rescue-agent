"""Which implementation of each feature every model uses.

To add a model: write or reuse one implementation per folder, add its spec here, and test it. Models
may share an implementation. ``LLM_MODEL`` can only name a model listed here.
"""

from app.config import Settings
from app.core.errors import ConfigError
from app.llm.client import LlmClient, ModelSpec
from app.llm.completion.deepseek_chat import DeepSeekChat
from app.llm.errors.deepseek import DeepSeekErrors
from app.llm.limits.deepseek_flash import DEEPSEEK_FLASH_LIMITS
from app.llm.pricing.deepseek_flash import DEEPSEEK_FLASH_PRICING
from app.llm.prompts.read_reason_v1 import ReadReasonV1
from app.llm.prompts.understand_v2 import UnderstandV2
from app.llm.retry.one_retry import OneRetry
from app.llm.usage.deepseek import DeepSeekUsage

DEEPSEEK_FLASH = ModelSpec(
    id="deepseek-flash",
    provider="deepseek",
    completion=DeepSeekChat(max_tokens=400),
    usage=DeepSeekUsage(),
    errors=DeepSeekErrors(),
    retry=OneRetry(call_timeout_s=8.0),
    prompt=UnderstandV2(),
    reason_prompt=ReadReasonV1(),
    limits=DEEPSEEK_FLASH_LIMITS,
    pricing=DEEPSEEK_FLASH_PRICING,
)

MODELS: dict[str, ModelSpec] = {spec.id: spec for spec in (DEEPSEEK_FLASH,)}


def spec_for(model: str) -> ModelSpec:
    try:
        return MODELS[model]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ConfigError(f"LLM_MODEL names no integrated model. Integrated: {known}") from None


def build_provider(settings: Settings) -> LlmClient:
    """The client of LLM_MODEL. Raises ConfigError for an unknown model or without LLM_API_KEY."""
    spec = spec_for(settings.llm_model)
    return LlmClient(spec, settings.require("llm_api_key"))
