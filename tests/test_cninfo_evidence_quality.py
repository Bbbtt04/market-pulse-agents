from datetime import datetime
from zoneinfo import ZoneInfo

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.cninfo import announcement_row_to_evidence


def _ctx() -> ToolRunContext:
    return ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=ZoneInfo("Asia/Shanghai")),
        window_end=datetime(2026, 7, 5, 9, 15, tzinfo=ZoneInfo("Asia/Shanghai")),
        stock_context=StockContext(code="000636", name="Fenghua"),
    )


def test_cninfo_evidence_omits_none_type_and_parses_published_date():
    evidence = announcement_row_to_evidence(
        {
            "title": "2025 annual dividend implementation announcement",
            "type": None,
            "date": "2026-07-04",
            "url": "https://example.test/a",
        },
        _ctx(),
    )

    assert evidence.text == "2025 annual dividend implementation announcement"
    assert evidence.published_at is not None
    assert evidence.published_at.date().isoformat() == "2026-07-04"


def test_cninfo_evidence_prioritizes_market_sensitive_announcements_over_policy_docs():
    abnormal = announcement_row_to_evidence(
        {
            "title": "\u5173\u4e8e\u80a1\u7968\u4ea4\u6613\u4e25\u91cd\u5f02\u5e38\u6ce2\u52a8\u7684\u516c\u544a",
            "type": "\u4e34\u65f6\u516c\u544a",
            "date": "2026-07-04",
            "url": "https://example.test/abnormal",
        },
        _ctx(),
    )
    policy_doc = announcement_row_to_evidence(
        {
            "title": "\u300a\u8463\u4e8b\u4f1a\u5ba1\u8ba1\u3001\u5408\u89c4\u4e0e\u98ce\u9669\u7ba1\u7406\u59d4\u5458\u4f1a\u5de5\u4f5c\u7ec6\u5219\u300b",
            "type": None,
            "date": "2026-07-04",
            "url": "https://example.test/policy",
        },
        _ctx(),
    )

    assert abnormal.relevance_score > policy_doc.relevance_score
    assert policy_doc.relevance_score < 0.6
