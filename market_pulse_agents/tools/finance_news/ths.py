from __future__ import annotations

import asyncio
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext
from market_pulse_agents.tools.finance_news.relevance import context_relevance_score, row_matches_context

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
THS_REALTIME_URL = "https://news.10jqka.com.cn/tapp/news/push/stock/"


class ThsRealtimeNewsTool:
    name = "ths_realtime_news"
    description = "Tonghuashun 7x24 market news filtered by stock context."
    serial = True

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        try:
            rows = await asyncio.to_thread(ths_realtime_news)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        relevant = [row for row in rows if row_matches_context(row, ctx)]
        relevant.sort(key=lambda row: (context_relevance_score(row, ctx), row.get("time", "")), reverse=True)
        drafts = [ths_realtime_row_to_evidence(row, ctx) for row in relevant[:20]]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=len(rows),
                matched_count=len(relevant),
                filtered_count=len(rows) - len(relevant),
                filter_strategy="row_matches_context(stock code/name/alias/concept), rank by relevance/time, then keep top 20",
            ),
        )


def ths_realtime_news(pages: int | None = None) -> list[dict]:
    page_count = pages if pages is not None else _env_int("THS_REALTIME_PAGES", 3)
    rows = []
    for page in range(1, max(page_count, 0) + 1):
        response = requests.get(
            THS_REALTIME_URL,
            params={"page": str(page), "tag": "", "track": "website"},
            headers={
                "User-Agent": UA,
                "Referer": "https://news.10jqka.com.cn/realtimenews.html",
                "Accept": "application/json,text/javascript,*/*;q=0.01",
                "X-Requested-With": "XMLHttpRequest",
            },
            timeout=15,
        )
        response.raise_for_status()
        rows.extend(parse_ths_realtime_news(response.json()))
    return rows


def parse_ths_realtime_news(payload: dict) -> list[dict]:
    rows = []
    for item in payload.get("data", {}).get("list", []) or []:
        rows.append(
            {
                "title": item.get("title", ""),
                "summary": (item.get("digest") or item.get("short") or "")[:800],
                "time": _timestamp_to_datetime(item.get("ctime")),
                "source": item.get("source") or "同花顺7x24",
                "url": item.get("url") or item.get("shareUrl") or "",
                "stocks": _parse_ths_stocks(item.get("stock")),
                "topics": _parse_ths_topics(item),
            }
        )
    return rows


def ths_realtime_row_to_evidence(row: dict, ctx: ToolRunContext) -> EvidenceDraft:
    stock = ctx.stock_context
    score = context_relevance_score(row, ctx)
    return EvidenceDraft(
        source="同花顺7x24",
        source_type=SourceType.NEWS,
        title=row.get("title", ""),
        text=row.get("summary", "") or row.get("title", ""),
        url=row.get("url") or None,
        published_at=parse_datetime(row.get("time", "")),
        stock_codes=[stock.code] if stock else [],
        boards=stock.concepts[:3] if stock else [],
        query=stock.name if stock else "",
        credibility_score=0.74,
        relevance_score=score,
        credential_used=False,
        raw_meta=row,
    )


def parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    except ValueError:
        return None


def _timestamp_to_datetime(value: object) -> str:
    try:
        timestamp = int(str(value))
    except (TypeError, ValueError):
        return ""
    return datetime.fromtimestamp(timestamp, tz=ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")


def _parse_ths_stocks(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    rows = []
    for item in value:
        if not isinstance(item, dict):
            continue
        code = item.get("stockCode") or item.get("code")
        name = item.get("name")
        if code or name:
            rows.append({"name": name or "", "code": code or ""})
    return rows


def _parse_ths_topics(item: dict) -> list[str]:
    topics = []
    for field_item in item.get("field", []) or []:
        if isinstance(field_item, dict) and field_item.get("name"):
            topics.append(str(field_item["name"]))
    for tag_item in item.get("tagInfo", []) or []:
        if isinstance(tag_item, dict) and tag_item.get("name"):
            topics.append(str(tag_item["name"]))
    return list(dict.fromkeys(topics))


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default
