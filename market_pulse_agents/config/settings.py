import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    app_name: str = "market-pulse-agents"
    timezone: str = "Asia/Shanghai"
    use_live_sources: bool = False
    database_url: str = "postgresql+psycopg://market_pulse:market_pulse@localhost:5432/market_pulse"
    redis_url: str = "redis://localhost:6379/0"
    supabase_url: str = ""
    supabase_anon_key: str = ""
    llm_provider: str = "deepseek"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_base_url: str = "https://api.deepseek.com"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    openai_base_url: str = ""
    embedding_provider: str = "qwen3_local"
    embedding_model: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_dimensions: int = 1024
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_device: str = "auto"
    embedding_batch_size: int = 8
    embedding_max_length: int = 4096
    reranker_provider: str = "qwen3_local"
    reranker_model: str = "Qwen/Qwen3-Reranker-0.6B"
    reranker_device: str = "auto"
    reranker_batch_size: int = 4
    reranker_max_length: int = 4096
    rag_top_k: int = 8
    rag_candidate_k: int = 40
    rag_similarity_threshold: float = 0.20
    agent_context_token_budget: int = 6000
    agent_history_token_budget: int = 1200
    agent_context_item_max_chars: int = 1600

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            app_name=_env("APP_NAME", cls.app_name),
            timezone=_env("TIMEZONE", cls.timezone),
            use_live_sources=_env("USE_LIVE_SOURCES", "false").lower() in {"1", "true", "yes"},
            database_url=_env("DATABASE_URL", cls.database_url),
            redis_url=_env("REDIS_URL", cls.redis_url),
            supabase_url=_env("SUPABASE_URL", ""),
            supabase_anon_key=_env("SUPABASE_ANON_KEY") or _env("SUPABASE_PUBLISHABLE_KEY", ""),
            llm_provider=_env("LLM_PROVIDER", cls.llm_provider),
            deepseek_api_key=_env("DEEPSEEK_API_KEY", ""),
            deepseek_model=_env("DEEPSEEK_MODEL", cls.deepseek_model),
            deepseek_base_url=_env("DEEPSEEK_BASE_URL", cls.deepseek_base_url),
            openai_api_key=_env("OPENAI_API_KEY", ""),
            openai_model=_env("OPENAI_MODEL", cls.openai_model),
            openai_base_url=_env("OPENAI_BASE_URL", ""),
            embedding_provider=_env("EMBEDDING_PROVIDER", cls.embedding_provider),
            embedding_model=_env("EMBEDDING_MODEL", cls.embedding_model),
            embedding_dimensions=int(_env("EMBEDDING_DIMENSIONS", str(cls.embedding_dimensions))),
            embedding_api_key=_env("EMBEDDING_API_KEY", ""),
            embedding_base_url=_env("EMBEDDING_BASE_URL", ""),
            embedding_device=_env("EMBEDDING_DEVICE", cls.embedding_device),
            embedding_batch_size=int(_env("EMBEDDING_BATCH_SIZE", str(cls.embedding_batch_size))),
            embedding_max_length=int(_env("EMBEDDING_MAX_LENGTH", str(cls.embedding_max_length))),
            reranker_provider=_env("RERANKER_PROVIDER", cls.reranker_provider),
            reranker_model=_env("RERANKER_MODEL", cls.reranker_model),
            reranker_device=_env("RERANKER_DEVICE", cls.reranker_device),
            reranker_batch_size=int(_env("RERANKER_BATCH_SIZE", str(cls.reranker_batch_size))),
            reranker_max_length=int(_env("RERANKER_MAX_LENGTH", str(cls.reranker_max_length))),
            rag_top_k=int(_env("RAG_TOP_K", str(cls.rag_top_k))),
            rag_candidate_k=int(_env("RAG_CANDIDATE_K", str(cls.rag_candidate_k))),
            rag_similarity_threshold=float(_env("RAG_SIMILARITY_THRESHOLD", str(cls.rag_similarity_threshold))),
            agent_context_token_budget=int(_env("AGENT_CONTEXT_TOKEN_BUDGET", str(cls.agent_context_token_budget))),
            agent_history_token_budget=int(_env("AGENT_HISTORY_TOKEN_BUDGET", str(cls.agent_history_token_budget))),
            agent_context_item_max_chars=int(_env("AGENT_CONTEXT_ITEM_MAX_CHARS", str(cls.agent_context_item_max_chars))),
        )


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, _dotenv_values().get(name, default))


@lru_cache(maxsize=1)
def _dotenv_values() -> dict[str, str]:
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values
