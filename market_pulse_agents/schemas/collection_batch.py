from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from market_pulse_agents.schemas.evidence import Evidence


CollectionBatchStatus = Literal["awaiting_review", "ingesting", "completed", "failed"]


class CollectionBatch(BaseModel):
    id: str
    trace_id: str
    trading_date: date
    window_start: datetime
    window_end: datetime
    status: CollectionBatchStatus = "awaiting_review"
    source_count: int = 0
    evidence_count: int = 0
    curated_event_count: int = 0
    duplicates_removed: int = 0
    routine_events_skipped: int = 0
    documents_created: int = 0
    documents_skipped: int = 0
    chunks_created: int = 0
    embeddings_created: int = 0
    approved_at: datetime | None = None
    completed_at: datetime | None = None
    error: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CollectionBatchDetail(CollectionBatch):
    evidence: list[Evidence] = Field(default_factory=list)
    sources: list[dict[str, Any]] = Field(default_factory=list)
