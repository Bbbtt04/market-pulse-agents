from __future__ import annotations

import asyncio
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext, WindowedRows
from market_pulse_agents.tools.finance_news.relevance import context_relevance_score, row_matches_context

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
THS_REALTIME_URL = "https://news.10jqka.com.cn/tapp/news/push/stock/"


class ThsRealtimeNewsTool:
    name = "ths_realtime_news"
    description = "Tonghuashun 7x24 market news filtered by stock context."
    serial = True
    scope = "global"

    async def run_all(self, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        try:
            collection = await asyncio.to_thread(collect_ths_realtime_news, ctx.window_start, ctx.window_end)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        drafts = [ths_realtime_row_to_evidence(row, ctx) for row in collection.rows]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=collection.raw_count,
                matched_count=len(collection.rows),
                filtered_count=collection.raw_count - len(collection.rows),
                filter_strategy="paginate until the premarket window start",
                request_count=collection.request_count,
                complete=collection.complete,
                stop_reason=collection.stop_reason,
            ),
        )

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


def ths_realtime_news_page(page: int) -> tuple[list[dict], int]:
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
    payload = response.json()
    return parse_ths_realtime_news(payload), int(payload.get("data", {}).get("total") or 0)


def ths_realtime_news(pages: int | None = None) -> list[dict]:
    page_count = pages if pages is not None else _env_int("THS_REALTIME_PAGES", 3)
    rows = []
    for page in range(1, max(page_count, 0) + 1):
        page_rows, _ = ths_realtime_news_page(page)
        rows.extend(page_rows)
    return rows


def collect_ths_realtime_news(
    window_start: datetime,
    window_end: datetime,
    *,
    fetch_page=None,
    max_pages: int | None = None,
) -> WindowedRows:
    page_fetcher = fetch_page or ths_realtime_news_page
    page_limit = max_pages or _env_int("THS_REALTIME_MAX_PAGES", 600)
    collected = []
    seen = set()
    raw_count = 0
    request_count = 0
    stop_reason = "page_limit_reached"
    complete = False
    for page in range(1, page_limit + 1):
        rows, total = page_fetcher(page)
        request_count += 1
        raw_count += len(rows)
        if not rows:
            stop_reason = "source_exhausted"
            complete = True
            break
        dated = []
        for row in rows:
            published_at = parse_datetime(row.get("time", ""))
            if published_at is not None:
                dated.append(published_at)
            if published_at is not None and not (window_start <= published_at <= window_end):
                continue
            identity = (row.get("url", ""), row.get("time", ""), row.get("title", ""))
            if identity not in seen:
                seen.add(identity)
                collected.append(row)
        if dated and min(dated) < window_start:
            stop_reason = "window_start_reached"
            complete = True
            break
        if total and raw_count >= total:
            stop_reason = "source_exhausted"
            complete = True
            break
    return WindowedRows(
        rows=collected,
        raw_count=raw_count,
        request_count=request_count,
        complete=complete,
        stop_reason=stop_reason,
    )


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


def _row_in_window(row: dict, ctx: ToolRunContext) -> bool:
    published_at = parse_datetime(row.get("time", ""))
    return published_at is None or ctx.window_start <= published_at <= ctx.window_end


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
