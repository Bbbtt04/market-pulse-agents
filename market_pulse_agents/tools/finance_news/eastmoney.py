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
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext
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
            }
        )
    return rows


def eastmoney_stock_news(code: str, page_size: int = 20) -> list[dict]:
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
                    "pageIndex": 1,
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


def eastmoney_global_news(page_size: int = 50) -> list[dict]:
    response = em_get(
        "https://np-weblist.eastmoney.com/comm/web/getFastNewsList",
        params={
            "client": "web",
            "biz": "web_724",
            "fastColumn": "102",
            "sortEnd": "",
            "pageSize": str(page_size),
            "req_trace": str(uuid.uuid4()),
        },
        headers={"User-Agent": UA, "Referer": "https://kuaixun.eastmoney.com/"},
        timeout=10,
    )
    return parse_eastmoney_global_news(response.json())


class EastmoneyStockNewsTool:
    name = "eastmoney_stock_news"
    description = "Eastmoney stock-specific news search."
    serial = True

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        code = input.get("stock_code", "")
        try:
            rows = await asyncio.to_thread(eastmoney_stock_news, code)
        except Exception as exc:  # noqa: BLE001 - source failures degrade the job
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        drafts = [stock_news_row_to_evidence(row, ctx) for row in rows]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=len(rows),
                matched_count=len(drafts),
                filtered_count=0,
                filter_strategy="股票代码关键词检索，未做二次相关性过滤",
            ),
        )


class EastmoneyGlobalNewsTool:
    name = "eastmoney_global_news"
    description = "Eastmoney 7x24 global finance news filtered by stock context."
    serial = True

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
