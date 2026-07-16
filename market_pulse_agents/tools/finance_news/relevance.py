from __future__ import annotations

from collections.abc import Iterable

from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext

GENERIC_TOPICS = {
    "A股",
    "股票",
    "公告",
    "中国",
    "上市公司",
    "电子",
    "沪股通",
    "深股通",
    "融资融券",
    "转融券",
    "百元股",
    "小盘股",
    "小盘成长",
    "昨日高振幅",
    "昨日涨停",
    "昨日连板",
    "昨日触板",
    "预盈预增",
    "年报预增",
    "2025年报预增",
    "2026年报预增",
    "江苏板块",
    "浙江板块",
    "广东板块",
    "北京板块",
    "上海板块",
    "深圳板块",
    "山东板块",
    "福建板块",
    "安徽板块",
    "四川板块",
    "湖北板块",
    "湖南板块",
    "河南板块",
    "河北板块",
    "天津板块",
    "重庆板块",
    "辽宁板块",
    "吉林板块",
    "黑龙江板块",
    "江西板块",
    "广西板块",
    "海南板块",
    "贵州板块",
    "云南板块",
    "陕西板块",
    "甘肃板块",
    "青海板块",
    "宁夏板块",
    "新疆板块",
    "西藏板块",
    "内蒙古板块",
    "山西板块",
}


def context_relevance_score(row: dict, ctx: ToolRunContext | StockContext | None) -> float:
    stock = _stock_context(ctx)
    if stock is None:
        return 0.0

    text = _row_text(row)
    row_stocks = _row_stocks(row)
    if _direct_stock_match(stock, text, row_stocks):
        return 0.96

    matched_topics = _topic_matches(stock, text, row.get("topics") or [])
    if matched_topics >= 2:
        return 0.72
    if matched_topics == 1:
        return 0.64
    return 0.0


def row_matches_context(row: dict, ctx: ToolRunContext | StockContext | None, *, min_score: float = 0.6) -> bool:
    return context_relevance_score(row, ctx) >= min_score


def _stock_context(ctx: ToolRunContext | StockContext | None) -> StockContext | None:
    if ctx is None:
        return None
    if isinstance(ctx, StockContext):
        return ctx
    return ctx.stock_context


def _row_text(row: dict) -> str:
    values = [
        row.get("title", ""),
        row.get("summary", ""),
        row.get("content", ""),
        row.get("short", ""),
        " ".join(_string_items(row.get("topics") or [])),
    ]
    return " ".join(value for value in values if value)


def _row_stocks(row: dict) -> list[dict]:
    raw = row.get("stocks")
    if raw is None:
        raw = row.get("stock")
    if not isinstance(raw, list):
        return []
    stocks = []
    for item in raw:
        if isinstance(item, dict):
            stocks.append(item)
    return stocks


def _direct_stock_match(stock: StockContext, text: str, row_stocks: list[dict]) -> bool:
    for item in row_stocks:
        code = str(item.get("code") or item.get("stockCode") or "")
        name = str(item.get("name") or "")
        if code and code == stock.code:
            return True
        if name and name == stock.name:
            return True

    direct_needles = [stock.code, stock.name, *stock.aliases]
    return any(needle and needle in text for needle in direct_needles)


def _topic_matches(stock: StockContext, text: str, row_topics: Iterable[object]) -> int:
    topic_text = " ".join(_string_items(row_topics))
    haystack = f"{text} {topic_text}"
    concepts = [stock.industry or "", *stock.concepts, *(board.name for board in stock.boards)]
    normalized = {_normalize_topic(item) for item in concepts}
    normalized.discard("")
    return sum(1 for item in normalized if item in haystack)


def _string_items(items: Iterable[object]) -> list[str]:
    values = []
    for item in items:
        if isinstance(item, str):
            values.append(item)
        elif isinstance(item, dict):
            name = item.get("name")
            if name:
                values.append(str(name))
    return values


def _normalize_topic(value: str) -> str:
    return normalize_context_topic(value)


def normalize_context_topic(value: str) -> str:
    value = (value or "").strip()
    if len(value) < 2:
        return ""
    if value in GENERIC_TOPICS:
        return ""
    return value
