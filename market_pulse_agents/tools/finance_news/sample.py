from datetime import timedelta

from market_pulse_agents.schemas.evidence import EvidenceDraft, SourceType
from market_pulse_agents.tools.base import ToolMeta, ToolResult, ToolRunContext


class SampleStableNewsTool:
    name = "sample_stable_news"
    description = "Deterministic offline sample evidence for local smoke tests."

    async def run(self, input: dict, ctx: ToolRunContext) -> ToolResult[list[EvidenceDraft]]:
        if ctx.stock_context is None:
            return ToolResult(ok=True, source=self.name, data=[])

        stock = ctx.stock_context
        published = ctx.window_end - timedelta(hours=1)
        drafts = [
            EvidenceDraft(
                source="巨潮资讯样例",
                source_type=SourceType.ANNOUNCEMENT,
                title=f"{stock.name}发布盘前公告样例",
                text=f"{stock.name}公告披露业务进展，需结合正式公告全文确认细节。",
                url=f"https://example.test/{stock.code}/announcement",
                published_at=published,
                stock_codes=[stock.code],
                boards=[stock.industry or ""],
                query=f"{stock.code} {stock.name} 公告",
                credibility_score=0.95,
                relevance_score=0.95,
                credential_used=False,
            ),
            EvidenceDraft(
                source="东方财富样例",
                source_type=SourceType.NEWS,
                title=f"{stock.name}所在板块关注度提升",
                text=f"公开财经资讯显示，{stock.name}相关板块在盘前受到市场关注。",
                url=f"https://example.test/{stock.code}/sector",
                published_at=published,
                stock_codes=[stock.code],
                boards=stock.concepts[:2],
                query=f"{stock.name} 板块",
                credibility_score=0.75,
                relevance_score=0.85,
                credential_used=False,
            ),
            EvidenceDraft(
                source="腾讯行情样例",
                source_type=SourceType.MARKET_DATA,
                title=f"{stock.name}估值与成交快照样例",
                text=f"{stock.name}盘前基本面摘要保留为行情快照，正式部署时接入腾讯财经与财报数据。",
                url=f"https://example.test/{stock.code}/quote",
                published_at=published,
                stock_codes=[stock.code],
                boards=stock.concepts[:2],
                query=f"{stock.name} 行情",
                credibility_score=0.8,
                relevance_score=0.8,
                credential_used=False,
            ),
        ]
        return ToolResult(
            ok=True,
            source=self.name,
            data=drafts,
            meta=ToolMeta(
                fetched_at=ctx.window_end,
                degraded=False,
                raw_count=len(drafts),
                matched_count=len(drafts),
                filtered_count=0,
                filter_strategy="样例数据源，返回固定测试证据",
            ),
        )
