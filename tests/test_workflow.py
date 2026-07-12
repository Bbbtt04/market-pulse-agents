import asyncio
from datetime import date

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.stock_context import service as stock_context_module
from market_pulse_agents.workflows.premarket_workflow import create_default_workflow
from tests.premarket_fakes import StaticPremarketLLM


def test_default_workflow_generates_markdown_with_traceable_evidence():
    workflow = create_default_workflow(use_live_sources=False, llm=StaticPremarketLLM())

    result = asyncio.run(workflow.run(stock_code="300750", trading_date=date(2026, 7, 6)))

    assert result.stock_code == "300750"
    assert result.status == "completed"
    assert result.brief is not None
    assert "宁德时代盘前消息" in result.brief.title
    assert "免责声明" in result.brief.markdown
    assert "ev_" in result.brief.markdown
    assert len(result.evidence) >= 3


def test_workflow_uses_watchlist_stock_context_for_unknown_stock():
    workflow = create_default_workflow(use_live_sources=False, llm=StaticPremarketLLM())
    stock_context = StockContext(
        code="603629",
        name="利通电子",
        industry="消费电子",
        concepts=["AI算力", "电子元件"],
    )

    result = asyncio.run(
        workflow.run(
            stock_code="603629",
            trading_date=date(2026, 7, 6),
            stock_context=stock_context,
        )
    )

    assert result.brief is not None
    assert result.brief.stock_name == "利通电子"
    assert "利通电子盘前消息" in result.brief.markdown
    assert "AI算力" in result.brief.markdown


def test_sample_workflow_does_not_call_live_stock_context_lookup(monkeypatch):
    calls = []

    def live_lookup(code: str) -> StockContext:
        calls.append(code)
        return StockContext(code=code, name="利通电子", industry="消费电子", concepts=["人工智能"])

    monkeypatch.setattr(stock_context_module, "eastmoney_stock_context", live_lookup)
    workflow = create_default_workflow(use_live_sources=False, llm=StaticPremarketLLM())

    result = asyncio.run(workflow.run(stock_code="603629", trading_date=date(2026, 7, 6)))

    assert calls == []
    assert result.stock_code == "603629"
