from datetime import datetime, timezone

from market_pulse_agents.schemas.analysis import FundamentalBrief, NewsAnalysis
from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.push import PushMessage, PushSource
from market_pulse_agents.schemas.stock import StockContext


class BriefWriterAgent:
    def write(
        self,
        stock_context: StockContext,
        news_analysis: NewsAnalysis,
        fundamental: FundamentalBrief,
        evidence: list[Evidence],
        window: PremarketWindow,
        warnings: list[str] | None = None,
    ) -> PushMessage:
        warnings = warnings or []
        headline = news_analysis.key_events[0].title if news_analysis.key_events else "暂无高可信新增事件"
        title = f"{stock_context.name}盘前消息：{headline}"
        sources = [
            PushSource(title=item.title, url=item.url, source=item.source)
            for item in sorted(evidence, key=lambda ev: ev.relevance_score, reverse=True)[:8]
        ]
        markdown = self._render_markdown(stock_context, news_analysis, fundamental, evidence, window, warnings)
        return PushMessage(
            stock_code=stock_context.code,
            stock_name=stock_context.name,
            title=title,
            markdown=markdown,
            generated_at=datetime.now(timezone.utc),
            window_start=window.window_start,
            window_end=window.window_end,
            sources=sources,
        )

    def _render_markdown(
        self,
        stock_context: StockContext,
        news_analysis: NewsAnalysis,
        fundamental: FundamentalBrief,
        evidence: list[Evidence],
        window: PremarketWindow,
        warnings: list[str],
    ) -> str:
        event_lines = []
        for index, event in enumerate(news_analysis.key_events, start=1):
            event_lines.append(
                f"{index}. {event.title}\n"
                f"   - 摘要：{event.summary}\n"
                f"   - 影响路径：{event.impact_path}\n"
                f"   - 情绪/可信度：{event.sentiment} / {event.confidence}\n"
                f"   - 证据：{', '.join(event.evidence_ids)}"
            )
        if not event_lines:
            event_lines.append("1. 暂未发现高可信新增事件，建议继续关注公告和主流财经媒体。")

        board_text = "、".join(stock_context.concepts[:5]) or stock_context.industry or "暂无明确板块标签"
        source_lines = [
            f"- {item.id} | {item.source} | {item.title}" + (f" | {item.url}" if item.url else "")
            for item in evidence[:8]
        ]
        warning_lines = [f"- {warning}" for warning in warnings] or ["- 暂无采集降级告警。"]
        risk_lines = [f"- {risk}" for risk in fundamental.risk_notes]

        return "\n\n".join(
            [
                f"# {stock_context.name}盘前消息",
                f"窗口：{window.window_start.isoformat()} -> {window.window_end.isoformat()}",
                "## 1. 今日最重要消息\n" + "\n".join(event_lines),
                f"## 2. 相关板块/同业线索\n- 板块/概念：{board_text}\n- {fundamental.sector_position or '暂无同业扩展信息。'}",
                "## 3. 社媒与市场关注点\n- MVP 当前以公开稳定源为主，登录态社媒源未启用；相关信息需后续增强源补充。",
                f"## 4. 基本面背景\n- {fundamental.company_profile}",
                "## 5. 需要留意的风险\n" + "\n".join([*risk_lines, *warning_lines]),
                "## 6. 信息来源\n" + ("\n".join(source_lines) if source_lines else "- 暂无可用来源。"),
                "免责声明：本文为公开信息整理与辅助分析，不构成投资建议。",
            ]
        )
