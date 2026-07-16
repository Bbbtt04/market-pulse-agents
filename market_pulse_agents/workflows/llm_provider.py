from __future__ import annotations

from market_pulse_agents.config.settings import Settings
from market_pulse_agents.workflows.langgraph_premarket import (
    OpenAIPremarketLLM,
    PremarketLLM,
)


class LLMProviderConfigurationError(RuntimeError):
    """Raised when the selected LLM provider cannot be configured safely."""


def create_premarket_llm(settings: Settings) -> PremarketLLM:
    return _create_llm(settings, json_mode=True)


def create_chat_llm(settings: Settings) -> OpenAIPremarketLLM:
    """Create a plain chat-completions client for the interactive Agent.

    DeepSeek's JSON response mode requires prompts to contain the word "json", while
    the Agent Playground intentionally returns normal source-grounded prose. Keep this
    separate from the structured premarket-brief client.
    """
    return _create_llm(settings, json_mode=False)


def _create_llm(settings: Settings, *, json_mode: bool) -> OpenAIPremarketLLM:
    provider = settings.llm_provider.strip().lower()
    if provider == "deepseek":
        return OpenAIPremarketLLM(
            api_key=_require_key(settings.deepseek_api_key, "DEEPSEEK_API_KEY"),
            model=settings.deepseek_model,
            base_url=settings.deepseek_base_url,
            json_mode=json_mode,
        )
    if provider == "openai":
        return OpenAIPremarketLLM(
            api_key=_require_key(settings.openai_api_key, "OPENAI_API_KEY"),
            model=settings.openai_model,
            base_url=settings.openai_base_url,
            json_mode=json_mode,
        )
    raise LLMProviderConfigurationError(
        f"Unsupported LLM_PROVIDER '{settings.llm_provider}'. "
        "Use 'deepseek' or 'openai'."
    )


def _require_key(value: str, env_name: str) -> str:
    key = value.strip()
    if not key:
        raise LLMProviderConfigurationError(f"{env_name} is required for the selected LLM provider")
    return key
