import asyncio
import json
import os
import random
import re
import threading
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext, WindowedRows
from market_pulse_agents.tools.finance_news.relevance import context_relevance_score, row_matches_context

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
EM_MIN_INTERVAL = float(os.getenv("EM_MIN_INTERVAL", "1.0"))
EM_SESSION = requests.Session()
EM_SESSION.headers.update({"User-Agent": UA})
_EM_LOCK = threading.Lock()
_EM_LAST_CALL = 0.0


def em_get(
    url: str,
    params: dict | None = None,
    headers: dict | None = None,
    timeout: int = 15,
    **kwargs,
) -> requests.Response:
    global _EM_LAST_CALL
    with _EM_LOCK:
        wait = EM_MIN_INTERVAL - (time.time() - _EM_LAST_CALL)
        if wait > 0:
            time.sleep(wait + random.uniform(0.1, 0.5))
        try:
            response = EM_SESSION.get(url, params=params, headers=headers, timeout=timeout, **kwargs)
            response.raise_for_status()
            return response
        finally:
            _EM_LAST_CALL = time.time()


def parse_eastmoney_stock_news_jsonp(text: str) -> list[dict]:
    start = text.index("(") + 1
    end = text.rindex(")")
    payload = json.loads(text[start:end])
    articles = payload.get("result", {}).get("cmsArticleWebOld", []) or []
    rows = []
    for article in articles:
        rows.append(
            {
                "title": strip_html(article.get("title", "")),
                "content": strip_html(article.get("content", ""))[:500],
                "time": article.get("date", ""),
                "source": article.get("mediaName", ""),
                "url": article.get("url", ""),
            }
        )
    return rows


def parse_eastmoney_global_news(payload: dict) -> list[dict]:
    rows = []
    for item in payload.get("data", {}).get("fastNewsList", []) or []:
        rows.append(
            {
                "title": item.get("title", ""),
                "summary": (item.get("summary", "") or "")[:500],
                "time": item.get("showTime", ""),
                "stocks": _parse_eastmoney_stock_list(item.get("stockList")),
            }
        )
    return rows


def _parse_eastmoney_stock_list(value: object) -> list[dict]:
    if not isinstance(value, list):
        return []
    stocks = []
    for item in value:
        tail = str(item).rsplit(".", 1)[-1]
        if re.fullmatch(r"\d{6}", tail):
            stocks.append({"code": tail, "name": ""})
    return stocks


def eastmoney_stock_news_page(code: str, page_index: int = 1, page_size: int = 20) -> list[dict]:
    cb = "jQuery_news"
    inner_params = json.dumps(
        {
            "uid": "",
            "keyword": code,
            "type": ["cmsArticleWebOld"],
            "client": "web",
            "clientType": "web",
            "clientVersion": "curr",
            "param": {
                "cmsArticleWebOld": {
                    "searchScope": "default",
                    "sort": "default",
                    "pageIndex": page_index,
                    "pageSize": page_size,
                    "preTag": "",
                    "postTag": "",
                }
            },
        },
        separators=(",", ":"),
    )
    response = em_get(
        "https://search-api-web.eastmoney.com/search/jsonp",
        params={"cb": cb, "param": inner_params},
        headers={"User-Agent": UA, "Referer": "https://so.eastmoney.com/"},
        timeout=15,
    )
    return parse_eastmoney_stock_news_jsonp(response.text)


def eastmoney_stock_news(code: str, page_size: int = 20) -> list[dict]:
    return eastmoney_stock_news_page(code, page_size=page_size)


def collect_eastmoney_stock_news(
    code: str,
    window_start: datetime,
    window_end: datetime,
    *,
    fetch_page=None,
    page_size: int = 20,
    max_pages: int | None = None,
) -> WindowedRows:
    page_fetcher = fetch_page or eastmoney_stock_news_page
    page_limit = max_pages or _env_int("EM_STOCK_NEWS_MAX_PAGES", 200)
    collected = []
    seen = set()
    raw_count = 0
    request_count = 0
    complete = False
    stop_reason = "page_limit_reached"
    for page in range(1, page_limit + 1):
        rows = page_fetcher(code, page, page_size)
        request_count += 1
        raw_count += len(rows)
        if not rows:
            complete = True
            stop_reason = "source_exhausted"
            break
        for row in rows:
            published_at = parse_datetime(row.get("time", ""))
            if published_at is not None and not (window_start <= published_at <= window_end):
                continue
            identity = (row.get("url", ""), row.get("time", ""), row.get("title", ""))
            if identity not in seen:
                seen.add(identity)
                collected.append(row)
        if len(rows) < page_size:
            complete = True
            stop_reason = "source_exhausted"
            break
    return WindowedRows(
        rows=collected,
        raw_count=raw_count,
        request_count=request_count,
        complete=complete,
        stop_reason=stop_reason,
    )


def eastmoney_global_news_page(sort_end: str = "", page_size: int = 50) -> tuple[list[dict], str]:
    response = em_get(
        "https://np-weblist.eastmoney.com/comm/web/getFastNewsList",
        params={
            "client": "web",
            "biz": "web_724",
            "fastColumn": "102",
            "sortEnd": sort_end,
            "pageSize": str(page_size),
            "req_trace": str(uuid.uuid4()),
        },
        headers={"User-Agent": UA, "Referer": "https://kuaixun.eastmoney.com/"},
        timeout=10,
    )
    payload = response.json()
    data = payload.get("data", {})
    return parse_eastmoney_global_news(payload), str(data.get("sortEnd") or "")


def eastmoney_global_news(page_size: int = 50) -> list[dict]:
    rows, _ = eastmoney_global_news_page(page_size=page_size)
    return rows


def collect_eastmoney_global_news(
    window_start: datetime,
    window_end: datetime,
    *,
    fetch_page=None,
    page_size: int = 50,
    max_pages: int | None = None,
) -> WindowedRows:
    page_fetcher = fetch_page or eastmoney_global_news_page
    page_limit = max_pages or _env_int("EM_GLOBAL_MAX_PAGES", 200)
    cursor = ""
    collected = []
    seen = set()
    raw_count = 0
    request_count = 0
    stop_reason = "page_limit_reached"
    complete = False
    for _ in range(page_limit):
        rows, next_cursor = page_fetcher(cursor, page_size)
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
            identity = (row.get("time", ""), row.get("title", ""), row.get("summary", ""))
            if identity not in seen:
                seen.add(identity)
                collected.append(row)
        if dated and min(dated) < window_start:
            stop_reason = "window_start_reached"
            complete = True
            break
        if not next_cursor or next_cursor == cursor:
            stop_reason = "source_exhausted"
            complete = True
            break
        cursor = next_cursor
    return WindowedRows(
        rows=collected,
        raw_count=raw_count,
        request_count=request_count,
        complete=complete,
        stop_reason=stop_reason,
    )


class EastmoneyStockNewsTool:
    name = "eastmoney_stock_news"
    description = "Eastmoney stock-specific news search."
    serial = True

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        code = input.get("stock_code", "")
        try:
            collection = await asyncio.to_thread(
                collect_eastmoney_stock_news,
                code,
                ctx.window_start,
                ctx.window_end,
            )
        except Exception as exc:  # noqa: BLE001 - source failures degrade the job
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        drafts = [stock_news_row_to_evidence(row, ctx) for row in collection.rows]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=collection.raw_count,
                matched_count=len(drafts),
                filtered_count=collection.raw_count - len(collection.rows),
                filter_strategy="paginate all stock-search pages and retain the premarket window",
                request_count=collection.request_count,
                complete=collection.complete,
                stop_reason=collection.stop_reason,
            ),
        )


class EastmoneyGlobalNewsTool:
    name = "eastmoney_global_news"
    description = "Eastmoney 7x24 global finance news filtered by stock context."
    serial = True
    scope = "global"

    async def run_all(self, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        try:
            collection = await asyncio.to_thread(collect_eastmoney_global_news, ctx.window_start, ctx.window_end)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        drafts = [global_news_row_to_evidence(row, ctx) for row in collection.rows]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=collection.raw_count,
                matched_count=len(collection.rows),
                filtered_count=collection.raw_count - len(collection.rows),
                filter_strategy="paginate by sortEnd until the premarket window start",
                request_count=collection.request_count,
                complete=collection.complete,
                stop_reason=collection.stop_reason,
            ),
        )

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        try:
            rows = await asyncio.to_thread(eastmoney_global_news)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        relevant = [row for row in rows if row_matches_context(row, ctx)]
        drafts = [global_news_row_to_evidence(row, ctx) for row in relevant[:20]]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=len(rows),
                matched_count=len(relevant),
                filtered_count=len(rows) - len(relevant),
                filter_strategy="row_matches_context(stock code/name/alias/concept), then keep top 20",
            ),
        )


def stock_news_row_to_evidence(row: dict, ctx: ToolRunContext) -> EvidenceDraft:
    stock = ctx.stock_context
    return EvidenceDraft(
        source=row.get("source") or "东方财富",
        source_type=SourceType.NEWS,
        title=row.get("title", ""),
        text=row.get("content", "") or row.get("title", ""),
        url=row.get("url") or None,
        published_at=parse_datetime(row.get("time", "")),
        stock_codes=[stock.code] if stock else [],
        boards=stock.concepts[:3] if stock else [],
        query=f"{stock.code} {stock.name}" if stock else "",
        credibility_score=0.72,
        relevance_score=0.85,
        credential_used=False,
        raw_meta=row,
    )


def global_news_row_to_evidence(row: dict, ctx: ToolRunContext) -> EvidenceDraft:
    stock = ctx.stock_context
    text = row.get("summary", "") or row.get("title", "")
    return EvidenceDraft(
        source="东方财富全球资讯",
        source_type=SourceType.NEWS,
        title=row.get("title", ""),
        text=text,
        url=None,
        published_at=parse_datetime(row.get("time", "")),
        stock_codes=[stock.code] if stock else [],
        boards=stock.concepts[:3] if stock else [],
        query=stock.name if stock else "",
        credibility_score=0.7,
        relevance_score=context_relevance_score(row, ctx),
        credential_used=False,
        raw_meta=row,
    )


def _row_in_window(row: dict, ctx: ToolRunContext) -> bool:
    published_at = parse_datetime(row.get("time", ""))
    return published_at is None or ctx.window_start <= published_at <= ctx.window_end


def parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    normalized = value.strip().replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(normalized, fmt)
            return parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
        except ValueError:
            continue
    return None


def strip_html(value: str) -> str:
    return re.sub(r"<[^>]+>", "", value or "").strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default
