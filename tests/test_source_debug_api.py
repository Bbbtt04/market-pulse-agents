from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.repositories.evidence_repository import InMemoryEvidenceRepository
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolMeta, ToolResult
from market_pulse_agents.workflows.langgraph_premarket import LangGraphPremarketWorkflow


class FakeSourceTool:
    name = "fake_news_source"
    description = "Fake source used to verify source collection diagnostics."

    async def run(self, input, ctx):
        return ToolResult(
            ok=True,
            source=self.name,
            data=[
                EvidenceDraft(
                    source=self.name,
                    source_type=SourceType.NEWS,
                    title="测试新闻标题",
                    text="测试新闻摘要",
                    url="https://example.test/news/1",
                    published_at=datetime.now(timezone.utc),
                    stock_codes=[ctx.stock_context.code],
                )
            ],
            meta=ToolMeta(fetched_at=ctx.window_end),
        )


def create_test_client():
    workflow = LangGraphPremarketWorkflow(
        tools=[FakeSourceTool()],
        repository=InMemoryEvidenceRepository(),
        llm=object(),
    )
    app = FastAPI()
    app.include_router(create_router(workflow=workflow))
    return TestClient(app)


def test_source_collection_debug_returns_per_source_items():
    client = create_test_client()

    response = client.post(
        "/api/debug/source-collection",
        headers={"Authorization": "Bearer debug-token"},
        json={"stock_code": "603629", "stock_name": "利通电子", "trading_date": "2026-07-13"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["stock_code"] == "603629"
    assert body["sources"][0]["tool_name"] == "fake_news_source"
    assert body["sources"][0]["returned_count"] == 1
    assert body["sources"][0]["items"][0]["title"] == "测试新闻标题"
    assert body["trace_id"]
