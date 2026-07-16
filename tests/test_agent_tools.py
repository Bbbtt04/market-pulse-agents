from market_pulse_agents.services.agent_tools import MarketSkillRunner, MarketWebSearch


def test_market_web_search_maps_live_search_rows_without_network():
    search = MarketWebSearch(
        fetch_page=lambda query, page, limit: [
            {"title": f"{query} 新闻", "content": "公开网页内容", "source": "测试来源", "url": "https://example.test/news"}
        ]
    )

    results = search.search("603629", limit=3)

    assert len(results) == 1
    assert results[0].title == "603629 新闻"
    assert results[0].kind == "web"


def test_market_skill_router_requires_a_share_code_and_routes_announcements():
    runner = MarketSkillRunner()

    assert runner.eligible_skill("帮我看看市场新闻") is None
    assert runner.eligible_skill("603629 最新新闻") == "eastmoney_stock_news"
    assert runner.eligible_skill("603629 最新公告") == "cninfo_announcements"
