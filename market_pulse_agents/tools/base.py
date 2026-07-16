from datetime import datetime
from typing import Generic, Protocol, TypeVar

from pydantic import BaseModel

from market_pulse_agents.schemas.stock import StockContext

I = TypeVar("I")
O = TypeVar("O")


class ToolRunContext(BaseModel):
    trace_id: str
    window_start: datetime
    window_end: datetime
    stock_context: StockContext | None = None


class ToolError(BaseModel):
    code: str
    message: str
    retryable: bool


class ToolMeta(BaseModel):
    fetched_at: datetime
    url: str | None = None
    credential_used: bool = False
    degraded: bool = False
    raw_count: int | None = None
    matched_count: int | None = None
    filtered_count: int | None = None
    filter_strategy: str | None = None
    request_count: int | None = None
    complete: bool | None = None
    stop_reason: str | None = None


class WindowedRows(BaseModel):
    rows: list[dict]
    raw_count: int
    request_count: int
    complete: bool
    stop_reason: str


class ToolResult(BaseModel, Generic[O]):
    ok: bool
    source: str
    data: O | None = None
    error: ToolError | None = None
    meta: ToolMeta | None = None


class SourceTool(Protocol[I, O]):
    name: str
    description: str

    async def run(self, input: I, ctx: ToolRunContext) -> ToolResult[O]:
        ...
