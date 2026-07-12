from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.push import PushMessage


class PremarketWindow(BaseModel):
    trading_date: date
    window_start: datetime
    window_end: datetime


class PremarketRunRequest(BaseModel):
    stock_code: str
    trading_date: date | None = None
    stock_name: str | None = None
    aliases: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)


class PremarketRunResult(BaseModel):
    status: Literal["completed", "degraded", "failed"]
    stock_code: str
    trading_date: date
    window: PremarketWindow
    evidence: list[Evidence] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    brief: PushMessage | None = None
    rag_trace_id: str | None = None
