from datetime import datetime

from pydantic import BaseModel, Field


class PushSource(BaseModel):
    title: str
    url: str | None = None
    source: str


class PushMessage(BaseModel):
    stock_code: str
    stock_name: str
    title: str
    markdown: str
    generated_at: datetime
    window_start: datetime
    window_end: datetime
    sources: list[PushSource] = Field(default_factory=list)
