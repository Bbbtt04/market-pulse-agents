from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.schemas.collection_batch import CollectionBatchStatus
from market_pulse_agents.schemas.rag import RAGIngestionSummary


class SourceDebugItem(BaseModel):
    title: str
    source_type: str
    url: str | None = None
    published_at: datetime | None = None
    stock_codes: list[str] = Field(default_factory=list)
    text_preview: str = ""
    relevance_score: float = 0.0
    credibility_score: float = 0.0


class SourceDebugRecord(BaseModel):
    tool_name: str
    source: str
    description: str
    status: Literal["completed", "empty", "failed"]
    returned_count: int = 0
    raw_count: int | None = None
    matched_count: int | None = None
    filtered_count: int | None = None
    filter_strategy: str | None = None
    items: list[SourceDebugItem] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)
    error_code: str | None = None
    error_message: str | None = None


class SourceCollectionDebugResponse(BaseModel):
    trace_id: str
    stock_code: str | None = None
    watchlist: list[StockContext] = Field(default_factory=list)
    trading_date: date
    window: PremarketWindow
    sources: list[SourceDebugRecord] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    assignments: dict[str, list[str]] = Field(default_factory=dict)
    agent_used: bool = False
    warnings: list[str] = Field(default_factory=list)
    batch_id: str | None = None
    batch_status: CollectionBatchStatus | None = None
    knowledge_ingestion: RAGIngestionSummary | None = None
    review_markdown_path: str | None = None
