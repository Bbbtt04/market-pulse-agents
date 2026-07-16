from market_pulse_agents.schemas.stock import StockContext, PeerRef, StockSeed
from market_pulse_agents.tools.finance_news import eastmoney as eastmoney_module
from market_pulse_agents.tools.stock_context import service as stock_context_module
from market_pulse_agents.tools.stock_context.service import StockContextService


def test_stock_context_builds_search_queries_from_seed_catalog():
    service = StockContextService(
        seeds=[
            StockSeed(
                code="300750",
                name="\u5b81\u5fb7\u65f6\u4ee3",
                aliases=["CATL"],
                industry="\u7535\u6c60",
                concepts=["\u52a8\u529b\u7535\u6c60", "\u50a8\u80fd"],
                peers=[PeerRef(code="002594", name="\u6bd4\u4e9a\u8fea", reason="\u52a8\u529b\u7535\u6c60\u540c\u4e1a")],
            )
        ],
        live_lookup=None,
    )

    context = service.get_context("300750")

    assert context.name == "\u5b81\u5fb7\u65f6\u4ee3"
    assert context.industry == "\u7535\u6c60"
    assert "CATL" in context.aliases
    assert "300750 \u5b81\u5fb7\u65f6\u4ee3" in context.search_queries
    assert "\u52a8\u529b\u7535\u6c60 \u5b81\u5fb7\u65f6\u4ee3" in context.search_queries
    assert "\u5b81\u5fb7\u65f6\u4ee3 \u540c\u4e1a \u6bd4\u4e9a\u8fea" in context.search_queries
    assert "\u5b81\u5fb7\u65f6\u4ee3 \u51cf\u6301" in context.search_queries


def test_unknown_stock_context_still_produces_safe_queries_without_lookup():
    context = StockContextService(live_lookup=None).get_context("688001")

    assert context.code == "688001"
    assert context.name == "688001"
    assert context.search_queries[:2] == ["688001", "688001 \u516c\u544a"]


def test_unknown_stock_context_can_be_enriched_from_live_lookup():
    service = StockContextService(
        live_lookup=lambda code: StockContext(
            code=code,
            name="\u5229\u901a\u7535\u5b50",
            industry="\u6d88\u8d39\u7535\u5b50",
            concepts=["\u4eba\u5de5\u667a\u80fd", "\u7b97\u529b\u6982\u5ff5"],
        )
    )

    context = service.get_context("603629")

    assert context.name == "\u5229\u901a\u7535\u5b50"
    assert context.industry == "\u6d88\u8d39\u7535\u5b50"
    assert "\u4eba\u5de5\u667a\u80fd" in context.concepts
    assert "\u7b97\u529b\u6982\u5ff5 \u5229\u901a\u7535\u5b50" in context.search_queries


def test_provided_watchlist_context_gets_missing_live_themes():
    service = StockContextService(
        live_lookup=lambda code: StockContext(
            code=code,
            name="\u5229\u901a\u7535\u5b50",
            industry="\u6d88\u8d39\u7535\u5b50",
            concepts=["\u4eba\u5de5\u667a\u80fd", "\u7b97\u529b\u6982\u5ff5"],
        )
    )

    context = service.enrich_context(StockContext(code="603629", name="\u5229\u901a\u7535\u5b50"))

    assert context.industry == "\u6d88\u8d39\u7535\u5b50"
    assert "\u4eba\u5de5\u667a\u80fd" in context.concepts


def test_live_context_lookup_retries_transient_failure():
    attempts = []

    def live_lookup(code: str) -> StockContext:
        attempts.append(code)
        if len(attempts) == 1:
            raise RuntimeError("temporary source failure")
        return StockContext(
            code=code,
            name="\u5229\u901a\u7535\u5b50",
            industry="\u6d88\u8d39\u7535\u5b50",
            concepts=["\u4eba\u5de5\u667a\u80fd"],
        )

    context = StockContextService(live_lookup=live_lookup).get_context("603629")

    assert attempts == ["603629", "603629"]
    assert context.name == "\u5229\u901a\u7535\u5b50"
    assert context.concepts == ["\u4eba\u5de5\u667a\u80fd"]


def test_live_context_lookup_uses_success_cache():
    calls = []

    def live_lookup(code: str) -> StockContext:
        calls.append(code)
        return StockContext(
            code=code,
            name="\u5229\u901a\u7535\u5b50",
            industry="\u6d88\u8d39\u7535\u5b50",
            concepts=["\u7b97\u529b\u6982\u5ff5"],
        )

    service = StockContextService(live_lookup=live_lookup)

    first = service.get_context("603629")
    second = service.enrich_context(StockContext(code="603629", name="\u5229\u901a\u7535\u5b50"))

    assert calls == ["603629"]
    assert first.concepts == second.concepts


def test_eastmoney_stock_context_keeps_board_tags_when_quote_lookup_fails(monkeypatch):
    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def json(self) -> dict:
            return self._payload

    def fake_em_get(url: str, **kwargs) -> FakeResponse:
        if "stock/get" in url:
            raise RuntimeError("proxy failed")
        if "slist/get" in url:
            return FakeResponse(
                {
                    "data": {
                        "diff": {
                            "0": {"f12": "BK1338", "f14": "\u6d88\u8d39\u7535\u5b50\u96f6\u90e8\u4ef6\u53ca\u7ec4\u88c5"},
                            "1": {"f12": "BK0800", "f14": "\u4eba\u5de5\u667a\u80fd"},
                            "2": {"f12": "BK1134", "f14": "\u7b97\u529b\u6982\u5ff5"},
                        }
                    }
                }
            )
        raise AssertionError(url)

    monkeypatch.setattr(eastmoney_module, "em_get", fake_em_get)

    context = stock_context_module.eastmoney_stock_context("603629")

    assert context is not None
    assert context.name == "603629"
    assert context.industry == "\u6d88\u8d39\u7535\u5b50\u96f6\u90e8\u4ef6\u53ca\u7ec4\u88c5"
    assert "\u4eba\u5de5\u667a\u80fd" in context.concepts
    assert "\u7b97\u529b\u6982\u5ff5" in context.concepts
