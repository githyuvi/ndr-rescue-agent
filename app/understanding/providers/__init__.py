"""LLM providers (LLD 06 §3.6). Only app.understanding.gateway imports this package (I2)."""

from app.config import Settings
from app.understanding.providers.base import LlmProvider, ProviderError, ProviderResult

__all__ = ["LlmProvider", "ProviderError", "ProviderResult", "build_provider"]


def build_provider(settings: Settings) -> LlmProvider:
    """By LLM_PROVIDER. Raises ConfigError without LLM_API_KEY. Only the chosen SDK is imported."""
    api_key = settings.require("llm_api_key")
    if settings.llm_provider == "gemini":
        from app.understanding.providers.gemini import GeminiProvider

        return GeminiProvider(api_key, settings.llm_model)
    from app.understanding.providers.deepseek import DeepSeekProvider

    return DeepSeekProvider(api_key, settings.llm_model)
