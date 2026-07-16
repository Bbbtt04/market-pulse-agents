from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.relevance import context_relevance_score, row_matches_context
from market_pulse_agents.tools.finance_news.ths import parse_ths_realtime_news, ths_realtime_row_to_evidence


def _ctx() -> ToolRunContext:
    return ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        stock_context=StockContext(
            code="603629",
            name="\u5229\u901a\u7535\u5b50",
            aliases=["Liton"],
            concepts=["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
            industry="\u5143\u4ef6",
        ),
    )


def test_parse_ths_realtime_news_extracts_rows_and_topics():
    rows = parse_ths_realtime_news(
        {
            "code": "200",
            "data": {
                "list": [
                    {
                        "title": "\u56fd\u65c5\u8054\u5408\uff1a\u83b7\u8bc1\u76d1\u4f1a\u6ce8\u518c\u6279\u590d",
                        "digest": "\u516c\u53f8\u53d1\u884c\u80a1\u4efd\u8d2d\u4e70\u8d44\u4ea7\u4e8b\u9879\u83b7\u6279\u3002",
                        "url": "https://news.10jqka.com.cn/20260705/c677958116.shtml",
                        "ctime": "1783257771",
                        "source": "",
                        "stock": [{"name": "\u56fd\u65c5\u8054\u5408", "stockCode": "600358"}],
                        "field": [{"name": "\u65c5\u6e38"}],
                        "tagInfo": [{"name": "\u8bc1\u76d1\u4f1a", "score": "0.766"}],
                    }
                ]
            },
        }
    )

    assert rows == [
        {
            "title": "\u56fd\u65c5\u8054\u5408\uff1a\u83b7\u8bc1\u76d1\u4f1a\u6ce8\u518c\u6279\u590d",
            "summary": "\u516c\u53f8\u53d1\u884c\u80a1\u4efd\u8d2d\u4e70\u8d44\u4ea7\u4e8b\u9879\u83b7\u6279\u3002",
            "time": "2026-07-05 21:22:51",
            "source": "\u540c\u82b1\u987a7x24",
            "url": "https://news.10jqka.com.cn/20260705/c677958116.shtml",
            "stocks": [{"name": "\u56fd\u65c5\u8054\u5408", "code": "600358"}],
            "topics": ["\u65c5\u6e38", "\u8bc1\u76d1\u4f1a"],
        }
    ]


def test_context_relevance_allows_concept_matches_but_scores_direct_stock_higher():
    ctx = _ctx()
    concept_row = {
        "title": "AI\u7b97\u529b\u6d88\u8d39\u7535\u5b50\u4ea7\u4e1a\u94fe\u5173\u6ce8\u5ea6\u63d0\u5347",
        "summary": "\u673a\u6784\u79f0AI\u7b97\u529b\u4e0e\u6d88\u8d39\u7535\u5b50\u65b9\u5411\u51fa\u73b0\u65b0\u52a8\u5411\u3002",
        "topics": ["AI\u7b97\u529b", "\u6d88\u8d39\u7535\u5b50"],
    }
    direct_row = {
        "title": "\u5229\u901a\u7535\u5b50\u53d1\u5e03\u76f8\u5173\u516c\u544a",
        "summary": "",
        "stocks": [{"name": "\u5229\u901a\u7535\u5b50", "code": "603629"}],
    }

    assert row_matches_context(concept_row, ctx) is True
    assert context_relevance_score(direct_row, ctx) > context_relevance_score(concept_row, ctx)


def test_context_relevance_ignores_generic_market_topics():
    ctx = ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        stock_context=StockContext(
            code="603629",
            name="\u5229\u901a\u7535\u5b50",
            concepts=["\u6c5f\u82cf\u677f\u5757", "\u6caa\u80a1\u901a", "\u4eba\u5de5\u667a\u80fd"],
            industry="\u6d88\u8d39\u7535\u5b50",
        ),
    )

    generic_row = {
        "title": "\u6c5f\u82cf\u677f\u5757\u591a\u5bb6\u516c\u53f8\u62ab\u9732\u516c\u544a",
        "summary": "\u5e02\u573a\u5bf9\u5730\u57df\u677f\u5757\u5173\u6ce8\u5ea6\u63d0\u5347\u3002",
        "topics": ["\u6c5f\u82cf\u677f\u5757"],
    }
    industry_row = {
        "title": "\u4eba\u5de5\u667a\u80fd\u7b97\u529b\u4ea7\u4e1a\u94fe\u6709\u65b0\u52a8\u5411",
        "summary": "\u76f8\u5173\u4ea7\u4e1a\u94fe\u53d7\u5230\u5173\u6ce8\u3002",
        "topics": ["\u4eba\u5de5\u667a\u80fd"],
    }

    assert row_matches_context(generic_row, ctx) is False
    assert row_matches_context(industry_row, ctx) is True


def test_ths_realtime_evidence_uses_context_relevance_score():
    row = {
        "title": "AI\u7b97\u529b\u4e3b\u9898\u6295\u8d44\u518d\u6b21\u5174\u8d77",
        "summary": "\u76f8\u5173\u4ea7\u4e1a\u94fe\u53d7\u5230\u5173\u6ce8\u3002",
        "time": "2026-07-05 22:57:38",
        "url": "https://news.10jqka.com.cn/20260705/c677958116.shtml",
        "topics": ["AI\u7b97\u529b"],
        "stocks": [],
    }

    evidence = ths_realtime_row_to_evidence(row, _ctx())

    assert evidence.source == "\u540c\u82b1\u987a7x24"
    assert evidence.source_type == "news"
    assert evidence.relevance_score < 0.85
    assert evidence.published_at == datetime(2026, 7, 5, 22, 57, 38, tzinfo=ZoneInfo("Asia/Shanghai"))
