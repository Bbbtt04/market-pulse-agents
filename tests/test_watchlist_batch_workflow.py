from __future__ import annotations

import asyncio
from datetime import date

from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.schemas.analysis import NewsAnalysis
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolMeta, ToolResult
from market_pulse_agents.workflows.langgraph_premarket import (
    EvidenceRoute,
    EvidenceRoutingOutput,
    LangGraphPremarketWorkflow,
    PremarketLLMOutput,
    _select_routing_candidates,
)


class BatchLLM:
    def summarize(self, stock_context, evidence, window):
        return PremarketLLMOutput(
            title=f"{stock_context.name}????",
            analysis=NewsAnalysis(stock_code=stock_context.code),
            factual_markdown="## ??????\n- ????????",
        )

    def route_evidence(self, stocks, evidence, window):
        global_item = next(item for item in evidence if item.title == "AI???????")
        return EvidenceRoutingOutput(
            routes=[
                EvidenceRoute(
                    evidence_id=global_item.id,
                    stock_codes=["603629"],
                    reason="????AI??????",
                    confidence=0.91,
                )
            ]
        )


class GlobalTool:
    name = "global_news"
    description = "global news"
    scope = "global"

    def __init__(self):
        self.calls = 0

    async def run_all(self, ctx):
        self.calls += 1
        return ToolResult(
            ok=True,
            source=self.name,
            data=[
                EvidenceDraft(
                    source="????",
                    source_type=SourceType.NEWS,
                    title="AI???????",
                    text="????????????",
                    published_at=ctx.window_end,
                )
            ],
            meta=ToolMeta(fetched_at=ctx.window_end, raw_count=1, matched_count=1, filtered_count=0),
        )

    async def run(self, input, ctx):
        raise AssertionError("batch mode must call run_all once")


class StockTool:
    name = "stock_announcements"
    description = "stock announcements"

    def __init__(self):
        self.calls = []

    async def run(self, input, ctx):
        code = input["stock_code"]
        self.calls.append(code)
        return ToolResult(
            ok=True,
            source=self.name,
            data=[
                EvidenceDraft(
                    source="??",
                    source_type=SourceType.ANNOUNCEMENT,
                    title=f"{code}??",
                    text=f"{code}????",
                    published_at=ctx.window_end,
                    stock_codes=[code],
                )
            ],
            meta=ToolMeta(fetched_at=ctx.window_end, raw_count=1, matched_count=1, filtered_count=0),
        )


def test_batch_collection_routes_global_news_to_watchlist_once():
    global_tool = GlobalTool()
    stock_tool = StockTool()
    workflow = LangGraphPremarketWorkflow(
        tools=[global_tool, stock_tool],
        repository=InMemoryEvidenceRepository(),
        llm=BatchLLM(),
    )
    stocks = [
        StockContext(code="603629", name="????", concepts=["AI???"]),
        StockContext(code="002594", name="???", concepts=["?????"]),
    ]

    batch = asyncio.run(workflow.run_batch(stocks, trading_date=date(2026, 7, 13)))

    assert global_tool.calls == 1
    assert stock_tool.calls == ["603629", "002594"]
    assert set(batch.results) == {"603629", "002594"}
    assert any(item.title == "AI???????" for item in batch.results["603629"].evidence)
    assert not any(item.title == "AI???????" for item in batch.results["002594"].evidence)
    assert batch.results["603629"].brief is not None
    assert batch.results["002594"].brief is not None
    assert batch.source_debug[0].tool_name == "global_news"
    assert batch.source_debug[0].returned_count == 1


def test_evidence_repository_merges_stock_assignments_for_same_url():
    repository = InMemoryEvidenceRepository()
    merged = repository.upsert_many(
        [
            EvidenceDraft(
                source="渠道",
                source_type=SourceType.NEWS,
                title="同一新闻",
                text="正文",
                url="https://example.test/shared",
                stock_codes=["603629"],
            ),
            EvidenceDraft(
                source="渠道",
                source_type=SourceType.NEWS,
                title="同一新闻",
                text="正文",
                url="https://example.test/shared",
                stock_codes=["002594"],
            ),
        ]
    )

    assert len(merged) == 1
    assert merged[0].stock_codes == ["603629", "002594"]


def test_routing_candidate_prefilter_keeps_related_and_drops_unrelated_news():
    repository = InMemoryEvidenceRepository()
    evidence = repository.upsert_many(
        [
            EvidenceDraft(
                source="全局快讯",
                source_type=SourceType.NEWS,
                title="AI服务器订单增长",
                text="算力产业链出现新增订单。",
                raw_meta={"title": "AI服务器订单增长", "topics": ["AI服务器"]},
            ),
            EvidenceDraft(
                source="全局快讯",
                source_type=SourceType.NEWS,
                title="海外农产品价格变化",
                text="与电子行业无关。",
            ),
        ]
    )

    candidates = _select_routing_candidates(
        [StockContext(code="603629", name="利通电子", concepts=["AI服务器"])],
        evidence,
    )

    assert [item.title for item in candidates] == ["AI服务器订单增长"]


def test_debug_collection_does_not_call_llm():
    class NoLLMAllowed(BatchLLM):
        def route_evidence(self, stocks, evidence, window):
            raise AssertionError("debug collection must not call LLM")

    workflow = LangGraphPremarketWorkflow(
        tools=[GlobalTool()],
        repository=InMemoryEvidenceRepository(),
        llm=NoLLMAllowed(),
    )

    result = asyncio.run(
        workflow.debug_collect_watchlist(
            [],
            trading_date=date(2026, 7, 13),
        )
    )

    assert result.agent_used is False
    assert result.sources[0].returned_count == 1
    assert len(result.evidence) == 1
    assert result.evidence[0].stock_codes == []
    assert result.warnings == []
