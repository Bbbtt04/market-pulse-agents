from datetime import date, datetime, timezone

from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse, SourceDebugRecord
from market_pulse_agents.services.collection_markdown import render_collection_markdown, write_collection_markdown


def _result() -> SourceCollectionDebugResponse:
    return SourceCollectionDebugResponse(
        trace_id="trace-markdown",
        trading_date=date(2026, 7, 13),
        window=PremarketWindow(
            trading_date=date(2026, 7, 13),
            window_start=datetime(2026, 7, 10, 15, tzinfo=timezone.utc),
            window_end=datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc),
        ),
        sources=[
            SourceDebugRecord(
                tool_name="ths_realtime_news",
                source="同花顺 7x24",
                description="全量快讯",
                status="completed",
                returned_count=1,
            )
        ],
        evidence=[
            Evidence(
                id="ev-1",
                hash="hash-1",
                source="同花顺 7x24",
                source_type=SourceType.NEWS,
                title="利通电子相关消息",
                text="这是供人工审核的完整新闻正文。",
                url="https://example.test/news/1",
                published_at=datetime(2026, 7, 12, 8, 30, tzinfo=timezone.utc),
                stock_codes=["603629"],
                raw_meta={"fetched_at": datetime(2026, 7, 12, 8, 31, tzinfo=timezone.utc)},
            )
        ],
        warnings=["一个来源超时"],
    )


def test_markdown_review_contains_full_evidence_and_source_audit_data():
    markdown = render_collection_markdown(_result())

    assert "# 盘前全量采集审查" in markdown
    assert "同花顺 7x24" in markdown
    assert "这是供人工审核的完整新闻正文。" in markdown
    assert "https://example.test/news/1" in markdown
    assert "603629" in markdown
    assert "2026-07-12T08:31:00+00:00" in markdown
    assert "一个来源超时" in markdown


def test_write_collection_markdown_creates_trace_named_review_file(tmp_path):
    path = write_collection_markdown(_result(), directory=tmp_path)

    assert path.name == "2026-07-13_trace-markdown.md"
    assert path.read_text(encoding="utf-8").startswith("# 盘前全量采集审查")
