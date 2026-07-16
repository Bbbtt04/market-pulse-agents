from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class RAGKnowledgeBase(BaseModel):
    id: str
    slug: str
    name: str
    description: str | None = None
    visibility: Literal["private", "shared"] = "private"
    embedding_model: str
    embedding_dimensions: int
    document_count: int = 0
    chunk_count: int = 0
    last_ingested_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RAGDocument(BaseModel):
    id: str
    knowledge_base_id: str
    source: str
    source_type: str
    title: str
    raw_text: str = ""
    url: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    stock_codes: list[str] = Field(default_factory=list)
    boards: list[str] = Field(default_factory=list)
    checksum: str
    status: Literal["pending", "processing", "completed", "failed"] = "completed"
    metadata: dict[str, Any] = Field(default_factory=dict)
    chunk_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RAGChunk(BaseModel):
    id: str
    document_id: str
    knowledge_base_id: str
    chunk_index: int = 0
    content: str
    token_count: int = 0
    page_number: int | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class RAGChunkMatch(BaseModel):
    id: str
    document_id: str
    knowledge_base_id: str
    title: str
    content: str
    source: str
    source_type: str
    url: str | None = None
    stock_codes: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    chunk_index: int = 0
    page_number: int | None = None
    similarity: float = 0.0
    dense_score: float | None = None
    lexical_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RAGSearchResponse(BaseModel):
    query: str
    stock_code: str | None = None
    trace_id: str
    matches: list[RAGChunkMatch] = Field(default_factory=list)


class RAGStatus(BaseModel):
    embedding_provider: str
    embedding_model: str
    embedding_dimensions: int
    reranker_provider: str
    reranker_model: str
    top_k: int
    candidate_k: int
    similarity_threshold: float
    database_available: bool
    hybrid_search_available: bool = False
    knowledge_base_count: int = 0
    error: str | None = None


class RAGIngestionSummary(BaseModel):
    trace_id: str
    knowledge_base_id: str | None = None
    documents_seen: int = 0
    documents_created: int = 0
    documents_skipped: int = 0
    chunks_created: int = 0
    embeddings_created: int = 0
    status: Literal["completed", "degraded", "failed"] = "completed"
    error: str | None = None


class RAGTraceStep(BaseModel):
    name: str
    status: Literal["running", "completed", "skipped", "failed"]
    started_at: datetime
    finished_at: datetime | None = None
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None


class RAGTrace(BaseModel):
    trace_id: str
    stock_code: str | None = None
    trading_date: str | None = None
    steps: list[RAGTraceStep] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
