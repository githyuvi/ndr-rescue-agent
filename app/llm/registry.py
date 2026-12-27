"""Which implementation of each feature every model uses.

To add a model: write or reuse one implementation per folder, add its spec here, and test it. Models
may share an implementation. ``LLM_MODEL`` can only name a model listed here.
"""

from app.config import Settings
from app.core.errors import ConfigError
from app.llm.client import LlmClient, ModelSpec
from app.llm.completion.claude_messages import ClaudeMessages
from app.llm.completion.deepseek_chat import DeepSeekChat
from app.llm.completion.openai_chat import OpenAIChat
from app.llm.errors.claude import ClaudeErrors
from app.llm.errors.deepseek import DeepSeekErrors
from app.llm.errors.openai_compatible import OpenAICompatibleErrors
from app.llm.limits.claude_haiku_5_5 import CLAUDE_HAIKU_5_5_LIMITS
from app.llm.limits.claude_sonnet_5_6 import CLAUDE_SONNET_5_6_LIMITS
from app.llm.limits.deepseek_flash import DEEPSEEK_FLASH_LIMITS
from app.llm.limits.gpt_6_luna import GPT_6_LUNA_LIMITS
from app.llm.limits.sarvam_105b import SARVAM_105B_LIMITS
from app.llm.pricing.claude_haiku_5_5 import CLAUDE_HAIKU_5_5_PRICING
from app.llm.pricing.claude_sonnet_5_6 import CLAUDE_SONNET_5_6_PRICING
from app.llm.pricing.deepseek_flash import DEEPSEEK_FLASH_PRICING
from app.llm.pricing.gpt_6_luna import GPT_6_LUNA_PRICING
from app.llm.pricing.sarvam_105b import SARVAM_105B_PRICING
from app.llm.prompts.read_reason_v1 import ReadReasonV1
from app.llm.prompts.understand_v2 import UnderstandV2
from app.llm.retry.one_retry import OneRetry
from app.llm.usage.claude import ClaudeUsage
from app.llm.usage.deepseek import DeepSeekUsage
from app.llm.usage.openai_compatible import OpenAICompatibleUsage

DEEPSEEK_FLASH = ModelSpec(
    id="deepseek-flash",
    api_model="deepseek-flash",
    provider="deepseek",
    key_setting="llm_api_key",
    completion=DeepSeekChat(max_tokens=400),
    usage=DeepSeekUsage(),
    errors=DeepSeekErrors(),
    retry=OneRetry(call_timeout_s=8.0),
    prompt=UnderstandV2(),
    reason_prompt=ReadReasonV1(),
    limits=DEEPSEEK_FLASH_LIMITS,
    pricing=DEEPSEEK_FLASH_PRICING,
)


def _claude(id: str, api_model: str, completion: ClaudeMessages, limits, pricing) -> ModelSpec:
    return ModelSpec(
        id=id,
        api_model=api_model,
        provider="anthropic",
        key_setting="anthropic_api_key",
        completion=completion,
        usage=ClaudeUsage(),
        errors=ClaudeErrors(),
        retry=OneRetry(call_timeout_s=8.0),
        prompt=UnderstandV2(),
        reason_prompt=ReadReasonV1(),
        limits=limits,
        pricing=pricing,
    )


def _haiku(id: str, *, effort: str, thinking: bool) -> ModelSpec:
    completion = ClaudeMessages(max_tokens=2000 if thinking else 400, effort=effort, thinking=thinking)
    return _claude(id, "claude-haiku-5-5", completion, CLAUDE_HAIKU_5_5_LIMITS, CLAUDE_HAIKU_5_5_PRICING)


CLAUDE_HAIKU = _haiku("claude-haiku-5-5", effort="low", thinking=False)
CLAUDE_HAIKU_MEDIUM = _haiku("claude-haiku-5-5-medium", effort="medium", thinking=True)
CLAUDE_HAIKU_HIGH = _haiku("claude-haiku-5-5-high", effort="high", thinking=True)

# Sonnet 5.6 cannot turn thinking off.
CLAUDE_SONNET = _claude(
    "claude-sonnet-5-6",
    "claude-sonnet-5-6",
    ClaudeMessages(max_tokens=2000, effort="low", thinking=True),
    CLAUDE_SONNET_5_6_LIMITS,
    CLAUDE_SONNET_5_6_PRICING,
)

GPT_6_LUNA = ModelSpec(
    id="gpt-6-luna",
    api_model="gpt-6-luna",
    provider="openai",
    key_setting="openai_api_key",
    completion=OpenAIChat(
        base_url="https://api.openai.com/v1",
        max_tokens=400,
        max_tokens_field="max_completion_tokens",
        options={"temperature": 0, "reasoning_effort": "none"},
    ),
    usage=OpenAICompatibleUsage(),
    errors=OpenAICompatibleErrors(),
    retry=OneRetry(call_timeout_s=8.0),
    prompt=UnderstandV2(),
    reason_prompt=ReadReasonV1(),
    limits=GPT_6_LUNA_LIMITS,
    pricing=GPT_6_LUNA_PRICING,
)

SARVAM_105B = ModelSpec(
    id="sarvam-105b-conversations",
    api_model="sarvam-105b-conversations",  # never reasons
    provider="sarvam",
    key_setting="sarvam_api_key",
    completion=OpenAIChat(
        base_url="https://api.sarvam.ai/v2",
        max_tokens=400,
        max_tokens_field="max_tokens",
        options={"temperature": 0},
    ),
    usage=OpenAICompatibleUsage(),
    errors=OpenAICompatibleErrors(),
    retry=OneRetry(call_timeout_s=8.0),
    prompt=UnderstandV2(),
    reason_prompt=ReadReasonV1(),
    limits=SARVAM_105B_LIMITS,
    pricing=SARVAM_105B_PRICING,
)

MODELS: dict[str, ModelSpec] = {
    spec.id: spec
    for spec in (
        DEEPSEEK_FLASH,
        CLAUDE_HAIKU,
        CLAUDE_HAIKU_MEDIUM,
        CLAUDE_HAIKU_HIGH,
        CLAUDE_SONNET,
        GPT_6_LUNA,
        SARVAM_105B,
    )
}


def spec_for(model: str) -> ModelSpec:
    try:
        return MODELS[model]
    except KeyError:
        known = ", ".join(sorted(MODELS))
        raise ConfigError(f"LLM_MODEL names no integrated model. Integrated: {known}") from None


def build_provider(settings: Settings) -> LlmClient:
    """The client of LLM_MODEL. Raises ConfigError for an unknown model or without its provider's key."""
    spec = spec_for(settings.llm_model)
    return LlmClient(spec, settings.require(spec.key_setting))
