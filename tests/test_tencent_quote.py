from datetime import datetime, timezone

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.tencent import parse_tencent_quote_response, quote_to_evidence


def test_parse_tencent_quote_response_extracts_market_snapshot():
    raw = (
        'v_sh603629="1~利通电子~603629~166.61~174.06~160.86~211142~111792~99350~'
        '166.61~366~166.60~852~166.59~5~166.58~3~166.57~2~166.62~3~166.63~1~'
        '166.64~4~166.66~3~166.68~1~~20260703161432~-7.45~-4.28~175.28~'
        '160.86~166.61/211142/3533270916~211142~353327~8.18~81.78~~175.28~'
        '160.86~8.28~429.91~437.05~19.47~191.47~156.65~0.76~1216~167.34~'
        '40.28~149.37~~~1.68~353327.0916~0.0000~0~   A~GP-A";'
    )

    quote = parse_tencent_quote_response(raw)

    assert quote is not None
    assert quote.name == "利通电子"
    assert quote.code == "603629"
    assert quote.price == 166.61
    assert quote.change_pct == -4.28
    assert quote.pe_ttm == 81.78
    assert quote.pb == 19.47
    assert quote.market_cap_yi == 429.91


def test_quote_to_evidence_describes_direction_and_valuation():
    quote = parse_tencent_quote_response(
        'v_sz002594="51~比亚迪~002594~88.47~83.57~83.73~838982~461450~377531~'
        '88.46~472~88.45~836~88.44~130~88.43~90~88.42~70~88.47~2547~88.48~'
        '1457~88.49~531~88.50~857~88.51~124~~20260703161406~4.90~5.86~'
        '88.88~83.60~88.47/838982/7298140284~838982~729814~2.41~29.28~~'
        '88.88~83.60~6.32~3084.61~8065.98~3.48";'
    )
    ctx = ToolRunContext(
        trace_id="trace-1",
        window_start=datetime(2026, 7, 3, 15, 0, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 6, 9, 15, tzinfo=timezone.utc),
        stock_context=StockContext(code="002594", name="比亚迪", concepts=["新能源汽车"]),
    )

    evidence = quote_to_evidence(quote, ctx)

    assert evidence.source == "腾讯行情"
    assert evidence.title == "比亚迪行情快照：上涨5.86%"
    assert "PE(TTM) 29.28" in evidence.text
    assert "新能源汽车" in evidence.boards
