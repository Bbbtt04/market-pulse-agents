from __future__ import annotations

import asyncio
import re
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolError, ToolMeta, ToolResult, ToolRunContext

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


@dataclass(frozen=True)
class TencentQuote:
    code: str
    name: str
    price: float | None
    change: float | None
    change_pct: float | None
    high: float | None
    low: float | None
    turnover_pct: float | None
    pe_ttm: float | None
    pb: float | None
    market_cap_yi: float | None
    traded_amount_yi: float | None
    quote_time: datetime | None


class TencentQuoteTool:
    name = "tencent_quote"
    description = "Tencent real-time quote snapshot for A-share market data."

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        code = input.get("stock_code", "")
        try:
            quote = await asyncio.to_thread(tencent_quote, code)
        except Exception as exc:  # noqa: BLE001 - source failures degrade the job
            return ToolResult(
                ok=False,
                source=self.name,
                error=ToolError(code="source_error", message=str(exc), retryable=True),
                meta=ToolMeta(fetched_at=ctx.window_end, degraded=True),
            )
        if quote is None:
            return ToolResult(
                ok=True,
                source=self.name,
                data=[],
                meta=ToolMeta(
                    fetched_at=ctx.window_end,
                    raw_count=0,
                    matched_count=0,
                    filtered_count=0,
                    filter_strategy="按股票代码获取行情快照",
                ),
            )
        return ToolResult(
            ok=True,
            source=self.name,
            data=[quote_to_evidence(quote, ctx)],
            meta=ToolMeta(fetched_at=ctx.window_end, raw_count=1, matched_count=1, filtered_count=0, filter_strategy="按股票代码获取行情快照"),
        )


def tencent_quote(code: str) -> TencentQuote | None:
    normalized = re.sub(r"\D", "", code)
    if not normalized:
        return None
    symbol = f"{market_prefix(normalized)}{normalized}"
    request = urllib.request.Request(
        f"https://qt.gtimg.cn/q={symbol}",
        headers={"User-Agent": UA},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        raw = response.read().decode("gbk", errors="ignore")
    return parse_tencent_quote_response(raw)


def parse_tencent_quote_response(raw: str) -> TencentQuote | None:
    if not raw or '"' not in raw:
        return None
    try:
        fields = raw.split('"', 2)[1].split("~")
    except IndexError:
        return None
    if len(fields) < 47 or not fields[1] or not fields[2]:
        return None
    return TencentQuote(
        code=fields[2],
        name=fields[1],
        price=_to_float(fields[3]),
        change=_to_float(fields[31]),
        change_pct=_to_float(fields[32]),
        high=_to_float(fields[33]),
        low=_to_float(fields[34]),
        turnover_pct=_to_float(fields[38]),
        pe_ttm=_to_float(fields[39]),
        pb=_to_float(fields[46]),
        market_cap_yi=_to_float(fields[44]),
        traded_amount_yi=_amount_wan_to_yi(fields[37]),
        quote_time=_parse_quote_time(fields[30]),
    )


def quote_to_evidence(quote: TencentQuote, ctx: ToolRunContext) -> EvidenceDraft:
    stock = ctx.stock_context
    display_name = stock.name if stock and stock.name != stock.code else quote.name
    direction = _direction_text(quote.change_pct)
    title = f"{display_name}行情快照：{direction}"
    snapshot = [
        _fmt("最新价", quote.price, "元"),
        _fmt("涨跌额", quote.change, "元"),
        _fmt("涨跌幅", quote.change_pct, "%"),
        _fmt("换手率", quote.turnover_pct, "%"),
        _fmt("成交额", quote.traded_amount_yi, "亿元"),
        _fmt("PE(TTM)", quote.pe_ttm, ""),
        _fmt("PB", quote.pb, ""),
        _fmt("总市值", quote.market_cap_yi, "亿元"),
    ]
    text = "；".join(item for item in snapshot if item)
    return EvidenceDraft(
        source="腾讯行情",
        source_type=SourceType.MARKET_DATA,
        title=title,
        text=text,
        url=f"https://gu.qq.com/{market_prefix(quote.code)}{quote.code}",
        published_at=quote.quote_time or ctx.window_end,
        stock_codes=[quote.code],
        boards=stock.concepts[:5] if stock else [],
        query=f"{quote.code} {display_name} 行情",
        credibility_score=0.86,
        relevance_score=0.78,
        credential_used=False,
        raw_meta=quote.__dict__,
    )


def market_prefix(code: str) -> str:
    if code.startswith(("6", "9")):
        return "sh"
    if code.startswith(("8", "4")):
        return "bj"
    return "sz"


def _direction_text(change_pct: float | None) -> str:
    if change_pct is None:
        return "暂无涨跌幅"
    if change_pct > 0:
        return f"上涨{change_pct:.2f}%"
    if change_pct < 0:
        return f"下跌{abs(change_pct):.2f}%"
    return "平盘"


def _fmt(label: str, value: float | None, suffix: str) -> str:
    if value is None:
        return ""
    return f"{label} {value:.2f}{suffix}" if suffix else f"{label} {value:.2f}"


def _to_float(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _amount_wan_to_yi(value: str) -> float | None:
    amount_wan = _to_float(value)
    if amount_wan is None:
        return None
    return amount_wan / 10000


def _parse_quote_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    except ValueError:
        return None
