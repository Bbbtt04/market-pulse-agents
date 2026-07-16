from datetime import datetime, timezone

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.eastmoney import global_news_row_to_evidence, row_matches_context
from market_pulse_agents.tools.finance_news.relevance import context_relevance_score


def _ctx() -> ToolRunContext:
    return ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        stock_context=StockContext(
            code="603629",
            name="\u5229\u901a\u7535\u5b50",
            concepts=["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
        ),
    )


def test_global_news_filter_allows_theme_match_as_candidate():
    ctx = _ctx()
    theme_row = {
        "title": "AI\u7b97\u529b\u6d88\u8d39\u7535\u5b50\u65b9\u5411\u53d7\u5173\u6ce8",
        "summary": "\u4ea7\u4e1a\u94fe\u516c\u53f8\u76d8\u524d\u70ed\u5ea6\u63d0\u5347\u3002",
        "topics": ["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
    }
    direct_row = {"title": "\u5229\u901a\u7535\u5b50\u53d1\u5e03\u65b0\u95fb", "summary": ""}

    assert row_matches_context(theme_row, ctx) is True
    assert context_relevance_score(direct_row, ctx) > context_relevance_score(theme_row, ctx)


def test_eastmoney_global_news_evidence_carries_relevance_score():
    ctx = _ctx()
    row = {
        "title": "AI\u7b97\u529b\u6d88\u8d39\u7535\u5b50\u65b9\u5411\u53d7\u5173\u6ce8",
        "summary": "\u4ea7\u4e1a\u94fe\u516c\u53f8\u76d8\u524d\u70ed\u5ea6\u63d0\u5347\u3002",
        "time": "2026-07-06 08:20:00",
        "topics": ["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
    }

    evidence = global_news_row_to_evidence(row, ctx)

    assert evidence.relevance_score == context_relevance_score(row, ctx)
    assert evidence.relevance_score < 0.85
