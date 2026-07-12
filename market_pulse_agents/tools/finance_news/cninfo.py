import asyncio
from datetime import datetime
from io import BytesIO
import os
import re
from zoneinfo import ZoneInfo

import requests

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
_CNINFO_ORGID_MAP: dict[str, str] = {}
CNINFO_STATIC_BASE_URL = "https://static.cninfo.com.cn"
DEFAULT_FULLTEXT_LIMIT = 5
DEFAULT_PDF_MAX_PAGES = 3
DEFAULT_PDF_TEXT_LIMIT = 2400


class CninfoAnnouncementTool:
    name = "cninfo_announcements"
    description = "Cninfo official announcement search."

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        code = input.get("stock_code", "")
        try:
            rows = await asyncio.to_thread(cninfo_announcements, code)
            rows = await asyncio.to_thread(enrich_cninfo_rows_with_pdf_text, rows)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        drafts = [announcement_row_to_evidence(row, ctx) for row in rows]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                raw_count=len(rows),
                matched_count=len(drafts),
                filtered_count=0,
                filter_strategy="巨潮按股票代码返回公告；对相关性较高且有 PDF 的前 5 条补抓正文",
            ),
        )


def cninfo_announcements(code: str, page_size: int = 30) -> list[dict]:
    response = requests.post(
        "https://www.cninfo.com.cn/new/hisAnnouncement/query",
        data={
            "stock": f"{code},{cninfo_orgid(code)}",
            "tabName": "fulltext",
            "pageSize": str(page_size),
            "pageNum": "1",
            "column": "",
            "category": "",
            "plate": "",
            "seDate": "",
            "searchkey": "",
            "secid": "",
            "sortName": "",
            "sortType": "",
            "isHLtitle": "true",
        },
        headers={
            "User-Agent": UA,
            "Content-Type": "application/x-www-form-urlencoded",
            "Referer": "https://www.cninfo.com.cn/new/disclosure",
            "Origin": "https://www.cninfo.com.cn",
        },
        timeout=15,
    )
    response.raise_for_status()
    return parse_cninfo_announcements(response.json())


def parse_cninfo_announcements(payload: dict) -> list[dict]:
    rows = []
    for item in payload.get("announcements", []) or []:
        row = {
            "title": item.get("announcementTitle", ""),
            "type": item.get("announcementTypeName", ""),
            "date": cninfo_ts_to_date(item.get("announcementTime")),
            "url": f"https://www.cninfo.com.cn/new/disclosure/detail?annoId={item.get('announcementId', '')}",
        }
        adjunct_url = item.get("adjunctUrl")
        pdf_url = cninfo_pdf_url(adjunct_url)
        if adjunct_url:
            row["adjunct_url"] = adjunct_url
        if pdf_url:
            row["pdf_url"] = pdf_url
        rows.append(row)
    return rows


def cninfo_pdf_url(adjunct_url: object) -> str | None:
    if not adjunct_url:
        return None
    value = str(adjunct_url).strip()
    if not value:
        return None
    if value.startswith(("http://", "https://")):
        return value
    return f"{CNINFO_STATIC_BASE_URL}/{value.lstrip('/')}"


def enrich_cninfo_rows_with_pdf_text(
    rows: list[dict],
    *,
    limit: int | None = None,
    max_pages: int | None = None,
    text_limit: int | None = None,
    fetch_pdf_text=None,
) -> list[dict]:
    enriched = [dict(row) for row in rows]
    fulltext_limit = _env_int("CNINFO_FULLTEXT_LIMIT", DEFAULT_FULLTEXT_LIMIT) if limit is None else limit
    if fulltext_limit <= 0:
        return enriched

    pdf_max_pages = _env_int("CNINFO_PDF_MAX_PAGES", DEFAULT_PDF_MAX_PAGES) if max_pages is None else max_pages
    pdf_text_limit = _env_int("CNINFO_PDF_TEXT_LIMIT", DEFAULT_PDF_TEXT_LIMIT) if text_limit is None else text_limit
    fetcher = fetch_pdf_text or fetch_cninfo_pdf_text
    ranked = sorted(
        [(index, row) for index, row in enumerate(enriched) if row.get("pdf_url")],
        key=lambda item: announcement_relevance_score(item[1].get("title", "")),
        reverse=True,
    )
    for _, row in ranked[:fulltext_limit]:
        try:
            full_text = fetcher(row["pdf_url"], pdf_max_pages, pdf_text_limit)
        except Exception as exc:  # noqa: BLE001
            row["pdf_error"] = str(exc)
            continue
        if full_text:
            row["full_text"] = full_text
    return enriched


def fetch_cninfo_pdf_text(pdf_url: str, max_pages: int, text_limit: int) -> str:
    response = requests.get(
        pdf_url,
        headers={
            "User-Agent": UA,
            "Referer": "https://www.cninfo.com.cn/new/disclosure",
        },
        timeout=20,
    )
    response.raise_for_status()
    return extract_pdf_text(response.content, max_pages=max_pages, text_limit=text_limit)


def extract_pdf_text(pdf_bytes: bytes, *, max_pages: int = DEFAULT_PDF_MAX_PAGES, text_limit: int = DEFAULT_PDF_TEXT_LIMIT) -> str:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    chunks = []
    for page in reader.pages[: max(0, max_pages)]:
        chunks.append(page.extract_text() or "")
    return clean_pdf_text("\n".join(chunks), text_limit=text_limit)


def clean_pdf_text(text: str, *, text_limit: int = DEFAULT_PDF_TEXT_LIMIT) -> str:
    lines = []
    for line in text.splitlines():
        cleaned = re.sub(r"\s+", " ", line).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)[: max(0, text_limit)]


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def cninfo_orgid(code: str) -> str:
    global _CNINFO_ORGID_MAP
    if not _CNINFO_ORGID_MAP:
        try:
            response = requests.get(
                "http://www.cninfo.com.cn/new/data/szse_stock.json",
                headers={"User-Agent": UA},
                timeout=15,
            )
            response.raise_for_status()
            _CNINFO_ORGID_MAP = {item["code"]: item["orgId"] for item in response.json().get("stockList", [])}
        except Exception:
            _CNINFO_ORGID_MAP = {}
    org_id = _CNINFO_ORGID_MAP.get(code)
    if org_id:
        return org_id
    if code.startswith("6"):
        return f"gssh0{code}"
    if code.startswith(("8", "4")):
        return f"gsbj0{code}"
    return f"gssz0{code}"


def cninfo_ts_to_date(value: object) -> str:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000).strftime("%Y-%m-%d")
    return str(value)[:10] if value else ""


def announcement_row_to_evidence(row: dict, ctx: ToolRunContext) -> EvidenceDraft:
    stock = ctx.stock_context
    title = row.get("title", "")
    announcement_type = row.get("type") or ""
    text = f"{announcement_type}: {title}" if announcement_type else title
    full_text = row.get("full_text") or ""
    if full_text:
        text = f"{text}\n\n{full_text}" if text else full_text
    return EvidenceDraft(
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        title=title,
        text=text,
        url=row.get("url") or None,
        published_at=parse_cninfo_date(row.get("date")),
        stock_codes=[stock.code] if stock else [],
        boards=stock.concepts[:3] if stock else [],
        query=f"{stock.code} {stock.name} 巨潮 公告" if stock else "",
        credibility_score=0.95,
        relevance_score=announcement_relevance_score(title),
        credential_used=False,
        raw_meta=row,
    )


def parse_cninfo_date(value: object) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    except ValueError:
        return None


def announcement_relevance_score(title: str) -> float:
    high_priority = [
        "严重异常波动",
        "异常波动",
        "减持",
        "权益变动",
        "分红派息",
        "权益分派",
        "一季度报告",
        "半年度报告",
        "年度报告",
        "业绩预告",
        "业绩快报",
        "重大资产",
        "关联交易",
        "诉讼",
        "处罚",
    ]
    low_priority = [
        "工作细则",
        "管理办法",
        "薪酬与考核",
        "述职报告",
        "法律意见",
        "内部控制评价",
        "内部控制审计",
        "ESG报告",
        "股东会决议",
        "董事会会议决议",
    ]
    if any(word in title for word in high_priority):
        return 0.98
    if any(word in title for word in low_priority):
        return 0.4
    return 0.82
