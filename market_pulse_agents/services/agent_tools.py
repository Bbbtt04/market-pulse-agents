from __future__ import annotations

import asyncio
import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

import requests

from market_pulse_agents.schemas.evidence import EvidenceDraft
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import ToolRunContext
from market_pulse_agents.tools.finance_news.cninfo import CninfoAnnouncementTool
from market_pulse_agents.tools.finance_news.eastmoney import EastmoneyStockNewsTool, eastmoney_stock_news_page


@dataclass(frozen=True)
class AgentExternalResult:
    title: str
    content: str
    source: str
    url: str | None = None
    kind: str = "web"


class MarketWebSearch:
    """Live public-web search backed by 360 Search, with an Eastmoney fallback."""

    def __init__(self, fetch_page: Callable[[str, int, int], list[dict]] | None = None) -> None:
        self._fetch_page = fetch_page

    def search(self, query: str, limit: int = 6) -> list[AgentExternalResult]:
        keyword = query.strip()
        if not keyword:
            return []
        if self._fetch_page is not None:
            rows = self._fetch_page(keyword, 1, limit)
            return _eastmoney_rows_to_results(rows[:limit])
        results = _search_360_web(keyword, limit)
        if results:
            return results
        rows = eastmoney_stock_news_page(keyword, 1, limit)
        return _eastmoney_rows_to_results(rows[:limit])


def _eastmoney_rows_to_results(rows: list[dict]) -> list[AgentExternalResult]:
    results = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        if not title:
            continue
        results.append(
            AgentExternalResult(
                title=title,
                content=str(row.get("content") or title).strip()[:1200],
                source=str(row.get("source") or "东方财富网页检索").strip(),
                url=str(row.get("url") or "").strip() or None,
            )
        )
    return results


def _search_360_web(query: str, limit: int) -> list[AgentExternalResult]:
    response = requests.get(
        "https://www.so.com/s",
        params={"q": query},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        timeout=12,
    )
    response.raise_for_status()
    results = []
    pattern = re.compile(
        r'<h3[^>]*class="res-title"[^>]*>\s*<a(?P<attrs>[^>]*)>(?P<title>.*?)</a></h3>(?P<body>.*?)(?=</li>)',
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(response.text):
        attrs = match.group("attrs")
        title = _plain_text(match.group("title"))
        url_match = re.search(r'data-mdurl="([^"]+)"', attrs, re.IGNORECASE)
        if not title or not url_match:
            continue
        results.append(
            AgentExternalResult(
                title=title,
                content=_plain_text(match.group("body"))[:1200] or title,
                source="360 网页搜索",
                url=html.unescape(url_match.group(1)),
            )
        )
        if len(results) >= limit:
            break
    return results


def _plain_text(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()


class MarketSkillRunner:
    """Small, explicit Skill registry for live company news and announcements."""

    def __init__(self) -> None:
        self._news = EastmoneyStockNewsTool()
        self._announcements = CninfoAnnouncementTool()

    def eligible_skill(self, message: str) -> str | None:
        if not _extract_stock_code(message):
            return None
        return "cninfo_announcements" if "公告" in message else "eastmoney_stock_news"

    def run(self, message: str, trace_id: str) -> tuple[str | None, list[AgentExternalResult]]:
        code = _extract_stock_code(message)
        if not code:
            return None, []
        skill = self.eligible_skill(message)
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        ctx = ToolRunContext(
            trace_id=trace_id,
            window_start=now - timedelta(days=30),
            window_end=now,
            stock_context=StockContext(code=code, name=code, search_queries=[code]),
        )
        tool = self._announcements if skill == "cninfo_announcements" else self._news
        result = asyncio.run(tool.run({"stock_code": code}, ctx))
        if not result.ok:
            message = result.error.message if result.error else "skill returned no result"
            raise RuntimeError(message)
        drafts = result.data or []
        return skill, [_draft_to_external(item, skill) for item in drafts[:8]]


def _extract_stock_code(message: str) -> str | None:
    match = re.search(r"(?<!\d)([036689]\d{5})(?!\d)", message)
    return match.group(1) if match else None


def _draft_to_external(draft: EvidenceDraft, skill: str) -> AgentExternalResult:
    return AgentExternalResult(
        title=draft.title,
        content=draft.text[:1600],
        source=draft.source,
        url=draft.url,
        kind=f"skill:{skill}",
    )
