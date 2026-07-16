from datetime import datetime, timezone

from market_pulse_agents.agents.news_analyst_agent import NewsAnalystAgent, infer_sentiment
from market_pulse_agents.repositories.evidence_repository import make_evidence
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.stock import StockContext


def _market_evidence(title: str):
    return make_evidence(
        EvidenceDraft(
            source="腾讯行情",
            source_type=SourceType.MARKET_DATA,
            title=title,
            text=title,
            published_at=datetime(2026, 7, 3, 16, 0, tzinfo=timezone.utc),
            stock_codes=["002594"],
        )
    )


def test_infer_sentiment_from_market_direction_keywords():
    assert infer_sentiment(_market_evidence("比亚迪行情快照：上涨5.86%")) == "positive"
    assert infer_sentiment(_market_evidence("利通电子行情快照：下跌4.28%")) == "negative"


def test_news_analysis_keeps_market_snapshot_as_sentiment_signal():
    context = StockContext(code="603629", name="利通电子")
    announcements = [
        make_evidence(
            EvidenceDraft(
                source="巨潮资讯",
                source_type=SourceType.ANNOUNCEMENT,
                title=f"利通电子公告 {index}",
                text="董事会决议公告",
                stock_codes=["603629"],
                credibility_score=0.95,
                relevance_score=0.9,
            )
        )
        for index in range(8)
    ]
    quote = _market_evidence("利通电子行情快照：下跌4.28%")

    analysis = NewsAnalystAgent().analyze(context, [*announcements, quote])

    quote_events = [event for event in analysis.key_events if event.title.startswith("利通电子行情快照")]
    assert quote_events
    assert quote_events[0].sentiment == "negative"
