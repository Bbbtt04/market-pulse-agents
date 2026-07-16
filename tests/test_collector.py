import asyncio
from datetime import datetime, timezone

from market_pulse_agents.agents.news_collector_agent import NewsCollectorAgent
from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext


class WorkingTool:
    name = "working"
    description = "Returns one evidence item"

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        return ToolResult(
            ok=True,
            source=self.name,
            data=[
                EvidenceDraft(
                    source=self.name,
                    source_type=SourceType.NEWS,
                    title="宁德时代获得储能订单",
                    text="宁德时代披露储能业务订单进展。",
                    url="https://example.test/news/1",
                    published_at=ctx.window_end,
                    stock_codes=[ctx.stock_context.code],
                    boards=["储能"],
                    query="宁德时代 储能",
                    credibility_score=0.85,
                    relevance_score=0.9,
                    credential_used=False,
                )
            ],
            meta=ToolMeta(fetched_at=ctx.window_end, url="https://example.test/news/1"),
        )


class FailingTool:
    name = "failing"
    description = "Returns a retryable error"

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        return ToolResult(
            ok=False,
            source=self.name,
            error=ToolError(code="timeout", message="source timed out", retryable=True),
            meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
        )


def test_collector_keeps_evidence_when_one_source_fails():
    ctx = ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        stock_context=StockContext(code="300750", market="A", name="宁德时代"),
    )
    collector = NewsCollectorAgent(
        tools=[WorkingTool(), FailingTool()],
        repository=InMemoryEvidenceRepository(),
    )

    result = asyncio.run(collector.collect({"stock_code": "300750"}, ctx))

    assert len(result.evidence) == 1
    assert result.warnings == ["failing: timeout source timed out"]
