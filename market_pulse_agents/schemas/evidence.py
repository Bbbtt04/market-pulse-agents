from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class SourceType(StrEnum):
    NEWS = "news"
    SOCIAL = "social"
    ANNOUNCEMENT = "announcement"
    RESEARCH_REPORT = "research_report"
    PDF = "pdf"
    IMAGE_OCR = "image_ocr"
    WEBPAGE = "webpage"
    MARKET_DATA = "market_data"


class EvidenceDraft(BaseModel):
    source: str
    source_type: SourceType
    title: str
    text: str
    url: str | None = None
    author: str | None = None
    published_at: datetime | None = None
    stock_codes: list[str] = Field(default_factory=list)
    boards: list[str] = Field(default_factory=list)
    query: str = ""
    credibility_score: float = 0.5
    relevance_score: float = 0.5
    credential_used: bool = False
    raw_meta: dict[str, Any] | None = None


class Evidence(EvidenceDraft):
    id: str
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    hash: str
