from datetime import date, datetime

from market_pulse_agents.repositories.evidence_repository import make_evidence
from market_pulse_agents.schemas.analysis import KeyEvent, NewsAnalysis
from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.workflows.langgraph_premarket import render_fact_only_brief, select_evidence_for_prompt


def _evidence(source: str, source_type: SourceType, title: str, relevance: float):
    return make_evidence(
        EvidenceDraft(
            source=source,
            source_type=source_type,
            title=title,
            text=title,
            stock_codes=["600358"],
            credibility_score=0.95 if source_type == SourceType.ANNOUNCEMENT else 0.74,
            relevance_score=relevance,
        )
    )


def test_prompt_selection_keeps_relevant_wide_source_news_after_many_announcements():
    announcements = [
        _evidence("巨潮资讯", SourceType.ANNOUNCEMENT, f"重大资产重组公告 {index}", 0.98)
        for index in range(20)
    ]
    ths_news = _evidence("同花顺7x24", SourceType.NEWS, "国旅联合获证监会注册批复", 0.96)

    selected = select_evidence_for_prompt([*announcements, ths_news], limit=16)

    assert ths_news.id in {item.id for item in selected}


def test_render_brief_sources_include_evidence_referenced_by_analysis():
    announcement = _evidence("巨潮资讯", SourceType.ANNOUNCEMENT, "重大资产重组公告", 0.98)
    ths_news = _evidence("同花顺7x24", SourceType.NEWS, "国旅联合获证监会注册批复", 0.96)
    filler = [_evidence("巨潮资讯", SourceType.ANNOUNCEMENT, f"公告 {index}", 0.98) for index in range(10)]
    analysis = NewsAnalysis(
        stock_code="600358",
        key_events=[
            KeyEvent(
                title=ths_news.title,
                event_type="other",
                summary=ths_news.text,
                impact_path="公开新闻整理",
                sentiment="neutral",
                confidence="high",
                evidence_ids=[ths_news.id],
            )
        ],
    )

    markdown = render_fact_only_brief(
        stock_context=StockContext(code="600358", name="国旅联合"),
        window=PremarketWindow(
            trading_date=date(2026, 7, 6),
            window_start=datetime(2026, 7, 3, 15, 0),
            window_end=datetime(2026, 7, 6, 9, 15),
        ),
        llm_markdown="## 今日公开消息\n- 国旅联合获证监会注册批复",
        analysis=analysis,
        evidence=[announcement, *filler, ths_news],
        warnings=[],
    )

    assert "同花顺7x24" in markdown
    assert ths_news.id in markdown
