from __future__ import annotations

from urllib.parse import urlencode
from urllib.request import Request, urlopen

from market_pulse_agents.schemas.user_portal import StockSearchResult


SINA_SUGGEST_URL = "https://suggest3.sinajs.cn/suggest/type=11"


class SinaStockSuggestionProvider:
    def __init__(self, timeout_seconds: int = 5) -> None:
        self.timeout_seconds = timeout_seconds

    def search(self, query: str, limit: int = 8) -> list[StockSearchResult]:
        keyword = query.strip()
        if not keyword:
            return []

        request = Request(
            f"{SINA_SUGGEST_URL}&{urlencode({'key': keyword, 'name': 'suggestdata'})}",
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": "https://finance.sina.com.cn/",
                "Accept": "*/*",
            },
        )
        with urlopen(request, timeout=self.timeout_seconds) as response:
            payload = response.read().decode("gbk", errors="ignore")
        return parse_sina_suggestions(payload, limit=limit)


def parse_sina_suggestions(payload: str, limit: int = 8) -> list[StockSearchResult]:
    start = payload.find('"')
    end = payload.rfind('"')
    if start < 0 or end <= start:
        return []

    results: list[StockSearchResult] = []
    seen: set[str] = set()
    safe_limit = max(1, min(limit, 20))
    for item in payload[start + 1 : end].split(";"):
        fields = item.split(",")
        if len(fields) < 4:
            continue

        code = fields[2].strip()
        raw_symbol = (fields[3] or fields[0]).strip().lower()
        name = _first_non_empty(fields, 4, 6, 0) or code

        if len(code) != 6 or code in seen or _market(raw_symbol) is None or _is_index_symbol(raw_symbol):
            continue

        seen.add(code)
        results.append(
            StockSearchResult(
                symbol=code,
                name=name,
                aliases=[],
                themes=[],
                market="A",
            )
        )
        if len(results) >= safe_limit:
            break

    return results


def _first_non_empty(fields: list[str], *indexes: int) -> str:
    for index in indexes:
        if index < len(fields) and fields[index].strip():
            return fields[index].strip()
    return ""


def _market(symbol: str) -> str | None:
    if symbol.startswith(("sh", "sz", "bj")):
        return symbol[:2].upper()
    return None


def _is_index_symbol(symbol: str) -> bool:
    return symbol.startswith(("sh000", "sz399", "sz395", "bj899"))
