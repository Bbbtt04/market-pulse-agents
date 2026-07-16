from market_pulse_agents.schemas.analysis import FundamentalBrief, RecentAnnouncement
from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.schemas.stock import StockContext


class FundamentalAnalystAgent:
    def analyze(self, stock_context: StockContext, evidence: list[Evidence]) -> FundamentalBrief:
        recent_announcements = [
            RecentAnnouncement(
                title=item.title,
                date=item.published_at.date().isoformat() if item.published_at else item.fetched_at.date().isoformat(),
                summary=item.text[:120],
                evidence_id=item.id,
            )
            for item in evidence
            if item.source_type == SourceType.ANNOUNCEMENT or "公告" in item.title
        ][:3]
        concepts = "、".join(stock_context.concepts[:5]) if stock_context.concepts else "暂无板块标签"
        company_profile = f"{stock_context.name}({stock_context.code}) 所属行业为{stock_context.industry or '未知'}，关注概念包括{concepts}。"
        sector_position = (
            f"同业参考：{'、'.join(peer.name for peer in stock_context.peers[:5])}。"
            if stock_context.peers
            else None
        )
        risk_notes = ["本文只整理公开信息，不构成投资建议。"]
        if any(item.credibility_score < 0.6 for item in evidence):
            risk_notes.append("部分低可信度信息需等待公告或主流媒体确认。")
        return FundamentalBrief(
            stock_code=stock_context.code,
            company_profile=company_profile,
            sector_position=sector_position,
            recent_announcements=recent_announcements,
            risk_notes=risk_notes,
        )
