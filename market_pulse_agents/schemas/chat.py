from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from market_pulse_agents.schemas.context import ContextManifest
from market_pulse_agents.schemas.rag import RAGChunkMatch


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=12000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=12)
    knowledge_base_id: str | None = None
    stock_code: str | None = Field(default=None, max_length=16)
    enable_web_search: bool = False
    enable_skills: bool = True
    enable_model: bool = True


class AgentExternalResult(BaseModel):
    title: str
    content: str
    source: str
    url: str | None = None
    kind: str


class AgentChatResponse(BaseModel):
    trace_id: str
    answer: str
    answer_mode: Literal["model", "grounded_fallback"]
    matches: list[RAGChunkMatch] = Field(default_factory=list)
    external_results: list[AgentExternalResult] = Field(default_factory=list)
    context_manifest: ContextManifest
