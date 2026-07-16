from typing import Literal

from pydantic import BaseModel, Field


class BoardRef(BaseModel):
    name: str
    code: str | None = None
    type: Literal["industry", "concept", "region", "unknown"] = "unknown"


class PeerRef(BaseModel):
    code: str
    name: str
    reason: str


class StockSeed(BaseModel):
    code: str
    name: str
    aliases: list[str] = Field(default_factory=list)
    market: Literal["A", "HK", "US"] = "A"
    industry: str | None = None
    concepts: list[str] = Field(default_factory=list)
    boards: list[BoardRef] = Field(default_factory=list)
    peers: list[PeerRef] = Field(default_factory=list)


class StockContext(BaseModel):
    code: str
    market: Literal["A", "HK", "US"] = "A"
    name: str
    aliases: list[str] = Field(default_factory=list)
    industry: str | None = None
    concepts: list[str] = Field(default_factory=list)
    boards: list[BoardRef] = Field(default_factory=list)
    peers: list[PeerRef] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)
