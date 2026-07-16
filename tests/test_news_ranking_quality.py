from datetime import datetime, timezone

from market_pulse_agents.agents.news_analyst_agent import NewsAnalystAgent, infer_event_type, infer_sentiment
from market_pulse_agents.repositories.evidence_repository import make_evidence
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.stock import StockContext


def _announcement(title: str, relevance: float):
    return make_evidence(
        EvidenceDraft(
            source="cninfo",
            source_type=SourceType.ANNOUNCEMENT,
            title=title,
            text=title,
            published_at=datetime(2026, 7, 4, tzinfo=timezone.utc),
            stock_codes=["000636"],
            credibility_score=0.95,
            relevance_score=relevance,
        )
    )


def _news(title: str, relevance: float = 0.96):
    return make_evidence(
        EvidenceDraft(
            source="\u540c\u82b1\u987a7x24",
            source_type=SourceType.NEWS,
            title=title,
            text=title,
            published_at=datetime(2026, 7, 5, 21, 22, tzinfo=timezone.utc),
            stock_codes=["000636"],
            credibility_score=0.74,
            relevance_score=relevance,
        )
    )


def test_news_analysis_prefers_market_sensitive_announcements_over_policy_docs():
    context = StockContext(code="000636", name="Fenghua")
    important = _announcement("\u5173\u4e8e\u80a1\u7968\u4ea4\u6613\u4e25\u91cd\u5f02\u5e38\u6ce2\u52a8\u7684\u516c\u544a", 0.99)
    policy_docs = [
        _announcement("\u300a\u8463\u4e8b\u4f1a\u5ba1\u8ba1\u3001\u5408\u89c4\u4e0e\u98ce\u9669\u7ba1\u7406\u59d4\u5458\u4f1a\u5de5\u4f5c\u7ec6\u5219\u300b", 0.35),
        _announcement("\u300a\u52df\u96c6\u8d44\u91d1\u7ba1\u7406\u529e\u6cd5\u300b", 0.35),
        _announcement("\u300a\u8463\u4e8b\u548c\u9ad8\u7ea7\u7ba1\u7406\u4eba\u5458\u85aa\u916c\u4e0e\u8003\u6838\u7ba1\u7406\u5236\u5ea6\u300b", 0.35),
        _announcement("2025\u5e74\u5ea6\u5185\u90e8\u63a7\u5236\u8bc4\u4ef7\u62a5\u544a", 0.4),
    ]

    analysis = NewsAnalystAgent().analyze(context, [*policy_docs, important])

    assert analysis.key_events[0].title == important.title


def test_market_data_event_type_is_sentiment():
    evidence = make_evidence(
        EvidenceDraft(
            source="tencent",
            source_type=SourceType.MARKET_DATA,
            title="\u98ce\u534e\u9ad8\u79d1\u884c\u60c5\u5feb\u7167\uff1a\u4e0b\u8dcc5.57%",
            text="\u6da8\u8dcc\u5e45 -5.57%",
            stock_codes=["000636"],
        )
    )

    assert infer_event_type(evidence) == "sentiment"


def test_abnormal_volatility_announcement_is_risk_negative():
    evidence = _announcement("\u5173\u4e8e\u80a1\u7968\u4ea4\u6613\u4e25\u91cd\u5f02\u5e38\u6ce2\u52a8\u7684\u516c\u544a", 0.98)

    assert infer_event_type(evidence) == "risk"
    assert infer_sentiment(evidence) == "negative"


def test_news_analysis_uses_published_at_before_fetched_at_for_same_score():
    context = StockContext(code="000636", name="Fenghua")
    older = make_evidence(
        EvidenceDraft(
            source="cninfo",
            source_type=SourceType.ANNOUNCEMENT,
            title="\u65e7\u7684\u5173\u8054\u4ea4\u6613\u4e13\u9879\u8bf4\u660e",
            text="\u65e7\u516c\u544a",
            published_at=datetime(2026, 4, 29, tzinfo=timezone.utc),
            stock_codes=["000636"],
            credibility_score=0.95,
            relevance_score=0.98,
        ),
        fetched_at=datetime(2026, 7, 5, 9, 2, tzinfo=timezone.utc),
    )
    recent = make_evidence(
        EvidenceDraft(
            source="cninfo",
            source_type=SourceType.ANNOUNCEMENT,
            title="\u8fd1\u671f\u80a1\u7968\u4ea4\u6613\u4e25\u91cd\u5f02\u5e38\u6ce2\u52a8\u516c\u544a",
            text="\u8fd1\u671f\u516c\u544a",
            published_at=datetime(2026, 7, 3, tzinfo=timezone.utc),
            stock_codes=["000636"],
            credibility_score=0.95,
            relevance_score=0.98,
        ),
        fetched_at=datetime(2026, 7, 5, 9, 1, tzinfo=timezone.utc),
    )

    analysis = NewsAnalystAgent().analyze(context, [older, recent])

    assert analysis.key_events[0].title == recent.title


def test_news_analysis_keeps_relevant_wide_source_news_when_announcements_fill_top_slots():
    context = StockContext(code="600358", name="\u56fd\u65c5\u8054\u5408")
    announcements = [
        _announcement(f"\u91cd\u5927\u8d44\u4ea7\u91cd\u7ec4\u516c\u544a {index}", 0.98)
        for index in range(8)
    ]
    ths_news = _news("\u56fd\u65c5\u8054\u5408\uff1a\u53d1\u884c\u80a1\u4efd\u8d2d\u4e70\u8d44\u4ea7\u5e76\u52df\u96c6\u914d\u5957\u8d44\u91d1\u83b7\u8bc1\u76d1\u4f1a\u6ce8\u518c\u6279\u590d")

    analysis = NewsAnalystAgent().analyze(context, [*announcements, ths_news])

    titles = [event.title for event in analysis.key_events]
    assert ths_news.title in titles
