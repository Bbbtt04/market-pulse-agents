from datetime import datetime, timedelta, timezone

from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.services.event_curation import MarketEventCurator


BASE_TIME = datetime(2026, 7, 13, 7, 0, tzinfo=timezone.utc)


def _evidence(
    identifier: str,
    title: str,
    *,
    source: str = "同花顺7x24",
    source_type: SourceType = SourceType.NEWS,
    text: str | None = None,
    url: str | None = None,
    stock_codes: list[str] | None = None,
    published_at: datetime = BASE_TIME,
    credibility: float = 0.75,
) -> Evidence:
    return Evidence(
        id=identifier,
        hash=f"hash-{identifier}",
        source=source,
        source_type=source_type,
        title=title,
        text=text or title,
        url=url,
        stock_codes=stock_codes or [],
        published_at=published_at,
        credibility_score=credibility,
    )


def test_curator_merges_canonical_urls_and_preserves_provenance():
    first = _evidence(
        "one",
        "利通电子发布许可协议公告",
        url="https://news.test/item/1?utm_source=feed",
        stock_codes=["603629"],
    )
    second = _evidence(
        "two",
        "【快讯】利通电子发布许可协议公告（更新）",
        source="东方财富",
        url="https://news.test/item/1?spm=123",
        stock_codes=["603629"],
    )

    result = MarketEventCurator().curate([first, second])

    assert result.raw_count == 2
    assert result.event_count == 1
    assert result.duplicates_removed == 1
    assert result.events[0].raw_meta["duplicate_count"] == 2
    assert set(result.events[0].raw_meta["member_hashes"]) == {"hash-one", "hash-two"}
    assert len(result.events[0].raw_meta["source_urls"]) == 2


def test_curator_merges_close_rewrites_but_not_different_stock_codes():
    first = _evidence(
        "one",
        "利通电子控股孙公司拟签订许可协议暨关联交易",
        stock_codes=["603629"],
    )
    rewrite = _evidence(
        "two",
        "利通电子控股孙公司拟签署许可协议及关联交易",
        source="东方财富",
        stock_codes=["603629"],
        published_at=BASE_TIME + timedelta(hours=2),
    )
    other_stock = _evidence(
        "three",
        "其他电子控股孙公司拟签署许可协议及关联交易",
        stock_codes=["000001"],
        published_at=BASE_TIME + timedelta(hours=2),
    )

    result = MarketEventCurator().curate([first, rewrite, other_stock])

    assert result.event_count == 2
    assert sorted(item.raw_meta["duplicate_count"] for item in result.events) == [1, 2]


def test_curator_keeps_distinct_announcements_and_prefers_authoritative_source():
    announcement = _evidence(
        "official",
        "利通电子关于许可协议暨关联交易的公告",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        text="重要内容提示：控股孙公司拟签订许可协议。",
        stock_codes=["603629"],
        credibility=0.98,
    )
    repost = _evidence(
        "repost",
        "利通电子关于许可协议暨关联交易的公告",
        source="同花顺",
        text="利通电子公告控股孙公司拟签订许可协议。",
        stock_codes=["603629"],
    )
    distinct = _evidence(
        "distinct",
        "利通电子关于增加银行综合授信额度的公告",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        text="本公司董事会保证公告内容真实。公司拟增加银行综合授信额度。",
        stock_codes=["603629"],
    )

    result = MarketEventCurator().curate([announcement, repost, distinct])

    assert result.event_count == 2
    merged = next(item for item in result.events if item.raw_meta["duplicate_count"] == 2)
    assert merged.source == "巨潮资讯"
    assert merged.raw_meta["curated_event"] is True
    assert "相关股票：603629" in merged.text


def test_short_news_event_vector_text_is_compact():
    item = _evidence("long", "算力行业出现新增订单", text="事实内容。" * 1000)

    event = MarketEventCurator(max_news_chars=600).curate([item]).events[0]

    assert event.text.startswith("事件标题：算力行业出现新增订单")
    assert len(event.text) < 800
    assert event.raw_meta["curation_method"] == "exact+ngram"


def test_curator_skips_routine_title_only_announcement_but_keeps_material_event():
    routine = _evidence(
        "routine",
        "董事名单及其角色与职能",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        text="董事名单及其角色与职能",
    )
    material = _evidence(
        "material",
        "公司收到行政处罚决定书的公告",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        text="公司收到行政处罚决定书，涉及信息披露事项。",
    )

    result = MarketEventCurator().curate([routine, material])

    assert result.event_count == 1
    assert result.routine_events_skipped == 1
    assert result.duplicates_removed == 0
    assert result.events[0].title == material.title


def test_curator_skips_clearly_non_market_news_but_keeps_macro_supply_event():
    sports = _evidence("sports", "世界杯英格兰战胜挪威晋级四强")
    macro = _evidence("macro", "霍尔木兹海峡关闭推动国际原油价格上涨")

    result = MarketEventCurator().curate([sports, macro])

    assert result.event_count == 1
    assert result.routine_events_skipped == 1
    assert result.events[0].title == macro.title
