from typing import Literal

from pydantic import BaseModel, Field


class KeyEvent(BaseModel):
    title: str
    event_type: Literal[
        "earnings",
        "announcement",
        "policy",
        "sector",
        "supply_chain",
        "sentiment",
        "risk",
        "rumor",
        "other",
    ]
    summary: str
    impact_path: str
    sentiment: Literal["positive", "negative", "neutral", "mixed"]
    confidence: Literal["high", "medium", "low"]
    evidence_ids: list[str]


class IgnoredNoise(BaseModel):
    reason: str
    evidence_ids: list[str]


class NewsAnalysis(BaseModel):
    stock_code: str
    key_events: list[KeyEvent] = Field(default_factory=list)
    ignored_noise: list[IgnoredNoise] = Field(default_factory=list)


class RecentAnnouncement(BaseModel):
    title: str
    date: str
    summary: str
    evidence_id: str


class FundamentalBrief(BaseModel):
    stock_code: str
    company_profile: str
    valuation_snapshot: str | None = None
    financial_snapshot: str | None = None
    sector_position: str | None = None
    recent_announcements: list[RecentAnnouncement] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
