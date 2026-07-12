from __future__ import annotations

from market_pulse_agents.config.settings import Settings
from market_pulse_agents.workflows.langgraph_premarket import (
    OpenAIPremarketLLM,
    PremarketLLM,
    RuleBasedPremarketLLM,
)


class LLMProviderConfigurationError(RuntimeError):
    """Raised when the selected LLM provider cannot be configured safely."""


def create_premarket_llm(settings: Settings) -> PremarketLLM:
    provider = settings.llm_provider.strip().lower()
    if provider == "rule":
        return RuleBasedPremarketLLM()
    if provider == "deepseek":
        return OpenAIPremarketLLM(
            api_key=_require_key(settings.deepseek_api_key, "DEEPSEEK_API_KEY"),
            model=settings.deepseek_model,
            base_url=settings.deepseek_base_url,
        )
    if provider == "openai":
        return OpenAIPremarketLLM(
            api_key=_require_key(settings.openai_api_key, "OPENAI_API_KEY"),
            model=settings.openai_model,
            base_url=settings.openai_base_url,
        )
    raise LLMProviderConfigurationError(
        f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. "
        "Use 'deepseek', 'openai', or explicit offline mode 'rule'."
    )


def _require_key(value: str, env_name: str) -> str:
    key = value.strip()
    if not key:
        raise LLMProviderConfigurationError(f"{env_name} is required for the selected LLM provider")
    return key
