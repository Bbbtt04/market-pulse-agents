from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class StockSearchResult(BaseModel):
    symbol: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    market: Literal["A", "HK", "US"] = "A"


class WatchlistCreate(BaseModel):
    symbol: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    enabled: bool = True


class WatchlistItem(WatchlistCreate):
    id: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class NotificationSettingsUpdate(BaseModel):
    channel: str = "feishu"
    enabled: bool = False
    webhook_url: str | None = None


class NotificationSettings(BaseModel):
    channel: str = "feishu"
    enabled: bool = False
    webhook_url: str | None = None
    webhook_url_masked: str | None = None
    updated_at: datetime | None = None


class RunWatchlistRequest(BaseModel):
    trading_date: date | None = None
    send_notifications: bool = False


class PremarketRunRecord(BaseModel):
    id: str
    trading_date: date
    status: Literal["running", "completed", "degraded", "failed"]
    stock_count: int = 0
    brief_count: int = 0
    warning_count: int = 0
    error: str | None = None
    created_at: datetime | None = None
    finished_at: datetime | None = None


class PremarketBriefRecord(BaseModel):
    id: str
    run_id: str | None = None
    trading_date: date
    stock_symbol: str
    stock_name: str
    title: str
    markdown: str
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    status: Literal["completed", "degraded", "failed"] = "completed"
    generated_at: datetime | None = None
    rag_trace_id: str | None = None


class SourceStatusRecord(BaseModel):
    id: str
    run_id: str | None = None
    source: str
    status: Literal["completed", "degraded", "failed"]
    fetched_count: int = 0
    used_count: int = 0
    error: str | None = None
    created_at: datetime | None = None


class PremarketToday(BaseModel):
    trading_date: date
    watchlist_count: int
    latest_run: PremarketRunRecord | None = None
    briefs: list[PremarketBriefRecord] = Field(default_factory=list)
    source_statuses: list[SourceStatusRecord] = Field(default_factory=list)
    notification_settings: NotificationSettings | None = None
