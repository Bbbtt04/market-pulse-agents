from market_pulse_agents.schemas.user_portal import StockSearchResult
from market_pulse_agents.services.user_portal import MarketStockSearchService
from market_pulse_agents.tools.market_data.sina import parse_sina_suggestions


def test_parse_sina_suggestions_filters_indexes_and_keeps_a_share_stocks():
    payload = (
        'var suggestdata="'
        "sh000001,11,000001,sh000001,上证指数,,上证指数,99,1,,,;"
        "sz002050,11,002050,sz002050,三花智控,,三花智控,99,1,ESG,,"
        '";'
    )

    results = parse_sina_suggestions(payload, limit=5)

    assert [(item.symbol, item.name) for item in results] == [("002050", "三花智控")]


def test_market_stock_search_uses_remote_provider_for_missing_local_stock():
    def remote_search(query: str, limit: int) -> list[StockSearchResult]:
        assert query == "002050"
        assert limit == 5
        return [StockSearchResult(symbol="002050", name="三花智控")]

    results = MarketStockSearchService(stocks=[], remote_search=remote_search).search("002050", limit=5)

    assert [(item.symbol, item.name) for item in results] == [("002050", "三花智控")]


def test_market_stock_search_keeps_local_fallback_when_remote_provider_fails():
    def remote_search(query: str, limit: int) -> list[StockSearchResult]:
        raise TimeoutError("sina unavailable")

    results = MarketStockSearchService(remote_search=remote_search).search("002594", limit=5)

    assert results
    assert results[0].symbol == "002594"
