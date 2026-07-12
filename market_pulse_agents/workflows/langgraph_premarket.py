from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import date, datetime, timezone
from typing import Protocol, TypedDict
from uuid import uuid4
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from market_pulse_agents.agents.news_analyst_agent import NewsAnalystAgent
from market_pulse_agents.jobs.calendar import calculate_premarket_window
from market_pulse_agents.repositories.evidence_repository import EvidenceRepository, InMemoryEvidenceRepository
from market_pulse_agents.schemas.analysis import KeyEvent, NewsAnalysis
from market_pulse_agents.schemas.evidence import Evidence, EvidenceDraft, SourceType
from market_pulse_agents.schemas.job import PremarketRunResult, PremarketWindow
from market_pulse_agents.schemas.push import PushMessage, PushSource
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.tools.base import SourceTool, ToolRunContext
from market_pulse_agents.tools.finance_news.relevance import normalize_context_topic
from market_pulse_agents.tools.stock_context.service import StockContextService


class PremarketLLMOutput(BaseModel):
    title: str
    analysis: NewsAnalysis
    factual_markdown: str = Field(description="Fact-only markdown summary with source references.")


class PremarketLLM(Protocol):
    def summarize(
        self,
        stock_context: StockContext,
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> PremarketLLMOutput:
        ...


class PremarketGraphState(TypedDict, total=False):
    stock_code: str
    trading_date: date | None
    provided_stock_context: StockContext | None
    stock_context: StockContext
    window: PremarketWindow
    tool_ctx: ToolRunContext
    evidence: list[Evidence]
    warnings: list[str]
    llm_output: PremarketLLMOutput
    sanitized_markdown: str
    brief: PushMessage
    status: str


class LangGraphPremarketWorkflow:
    def __init__(
        self,
        tools: list[SourceTool[dict, list[EvidenceDraft]]],
        repository: EvidenceRepository | None = None,
        llm: PremarketLLM | None = None,
        stock_context_service: StockContextService | None = None,
        tz: ZoneInfo | None = None,
    ) -> None:
        self._tools = tools
        self._repository = repository or InMemoryEvidenceRepository()
        self._llm = llm or RuleBasedPremarketLLM()
        self._stock_context_service = stock_context_service or StockContextService()
        self._tz = tz or ZoneInfo("Asia/Shanghai")
        self._graph = create_premarket_graph(self)

    async def run(
        self,
        stock_code: str,
        trading_date: date | None = None,
        stock_context: StockContext | None = None,
    ) -> PremarketRunResult:
        state = await self._graph.ainvoke(
            {
                "stock_code": stock_code,
                "trading_date": trading_date,
                "provided_stock_context": stock_context,
                "warnings": [],
                "evidence": [],
            }
        )
        evidence = state.get("evidence", [])
        warnings = state.get("warnings", [])
        stock_context = state["stock_context"]
        target_date = state["window"].trading_date
        return PremarketRunResult(
            status="completed" if evidence else "degraded",
            stock_code=stock_context.code,
            trading_date=target_date,
            window=state["window"],
            evidence=evidence,
            warnings=warnings,
            brief=state.get("brief"),
        )

    def list_evidence(self) -> list[Evidence]:
        return self._repository.list_all()

    async def prepare_context(self, state: PremarketGraphState) -> PremarketGraphState:
        target_date = state.get("trading_date") or date.today()
        stock_context = state.get("provided_stock_context") or self._stock_context_service.get_context(state["stock_code"])
        stock_context = self._stock_context_service.enrich_context(stock_context)
        window = calculate_premarket_window(target_date, tz=self._tz)
        tool_ctx = ToolRunContext(
            trace_id=str(uuid4()),
            window_start=window.window_start,
            window_end=window.window_end,
            stock_context=stock_context,
        )
        return {
            **state,
            "stock_context": stock_context,
            "window": window,
            "tool_ctx": tool_ctx,
        }

    async def collect_sources(self, state: PremarketGraphState) -> PremarketGraphState:
        tool_ctx = state["tool_ctx"]
        outcomes = []
        for tool in self._tools:
            try:
                result = await tool.run({"stock_code": state["stock_context"].code}, tool_ctx)
            except Exception as exc:  # noqa: BLE001 - source failures must degrade the job
                outcomes.append(f"{tool.name}: exception {exc}")
                continue
            if not result.ok:
                if result.error is None:
                    outcomes.append(f"{result.source}: unknown error")
                else:
                    outcomes.append(f"{result.source}: {result.error.code} {result.error.message}")
                continue
            outcomes.extend(result.data or [])

        drafts = [item for item in outcomes if isinstance(item, EvidenceDraft)]
        warnings = [item for item in outcomes if isinstance(item, str)]
        evidence = self._repository.upsert_many(drafts)
        return {
            **state,
            "evidence": evidence,
            "warnings": [*state.get("warnings", []), *warnings],
        }

    async def summarize_with_llm(self, state: PremarketGraphState) -> PremarketGraphState:
        evidence = state.get("evidence", [])
        output = self._llm.summarize(state["stock_context"], evidence, state["window"])
        return {**state, "llm_output": output}

    async def compliance_check(self, state: PremarketGraphState) -> PremarketGraphState:
        markdown = state["llm_output"].factual_markdown
        return {**state, "sanitized_markdown": sanitize_investment_advice(markdown)}

    async def write_brief(self, state: PremarketGraphState) -> PremarketGraphState:
        output = state["llm_output"]
        stock_context = state["stock_context"]
        window = state["window"]
        evidence = state.get("evidence", [])
        markdown = render_fact_only_brief(
            stock_context=stock_context,
            window=window,
            llm_markdown=state["sanitized_markdown"],
            analysis=output.analysis,
            evidence=evidence,
            warnings=state.get("warnings", []),
        )
        brief = PushMessage(
            stock_code=stock_context.code,
            stock_name=stock_context.name,
            title=output.title or f"{stock_context.name}盘前消息",
            markdown=markdown,
            generated_at=datetime.now(timezone.utc),
            window_start=window.window_start,
            window_end=window.window_end,
            sources=[
                PushSource(title=item.title, url=item.url, source=item.source)
                for item in select_evidence_for_sources(evidence, output.analysis, limit=8)
            ],
        )
        return {**state, "brief": brief}


def create_premarket_graph(workflow: LangGraphPremarketWorkflow | None = None):
    graph = StateGraph(PremarketGraphState)
    graph.add_node("prepare_context", workflow.prepare_context if workflow else _passthrough)
    graph.add_node("collect_sources", workflow.collect_sources if workflow else _passthrough)
    graph.add_node("summarize_with_llm", workflow.summarize_with_llm if workflow else _passthrough)
    graph.add_node("compliance_check", workflow.compliance_check if workflow else _passthrough)
    graph.add_node("write_brief", workflow.write_brief if workflow else _passthrough)
    graph.add_edge(START, "prepare_context")
    graph.add_edge("prepare_context", "collect_sources")
    graph.add_edge("collect_sources", "summarize_with_llm")
    graph.add_edge("summarize_with_llm", "compliance_check")
    graph.add_edge("compliance_check", "write_brief")
    graph.add_edge("write_brief", END)
    return graph.compile()


async def _passthrough(state: PremarketGraphState) -> PremarketGraphState:
    return state


class RuleBasedPremarketLLM:
    def __init__(self, analyst: NewsAnalystAgent | None = None) -> None:
        self._analyst = analyst or NewsAnalystAgent()

    def summarize(
        self,
        stock_context: StockContext,
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> PremarketLLMOutput:
        analysis = self._analyst.analyze(stock_context, list(evidence))
        lines = []
        for event in analysis.key_events:
            lines.append(
                f"- {event.title}\n"
                f"  - 摘要：{event.summary}\n"
                f"  - 类型：{event.event_type}；情绪：{event.sentiment}；可信度：{event.confidence}\n"
                f"  - 证据：{', '.join(event.evidence_ids)}"
            )
        if not lines:
            lines.append("- 未发现新的高可信公开消息。")
        markdown = "## 今日公开消息\n" + "\n".join(lines)
        return PremarketLLMOutput(
            title=f"{stock_context.name}盘前消息",
            analysis=analysis,
            factual_markdown=markdown,
        )


class OpenAIPremarketLLM:
    def __init__(self, api_key: str, model: str = "gpt-4.1-mini", base_url: str | None = None) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required")
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise RuntimeError("langchain-openai is required when OPENAI_API_KEY is configured") from exc
        kwargs = {"api_key": api_key, "model": model, "temperature": 0}
        if base_url and base_url.strip():
            kwargs["base_url"] = base_url.strip()
        chat = ChatOpenAI(**kwargs)
        self._structured = chat.with_structured_output(PremarketLLMOutput)

    def summarize(
        self,
        stock_context: StockContext,
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> PremarketLLMOutput:
        messages = [
            (
                "system",
                "你是A股盘前公开消息整理 Agent。只总结公开事实，不提供投资建议、目标价、买卖评级或操作建议。"
                "所有结论必须来自证据，证据不足就写未发现可靠消息。",
            ),
            (
                "user",
                json.dumps(
                    {
                        "stock": stock_context.model_dump(mode="json"),
                        "window": window.model_dump(mode="json"),
                        "evidence": [_evidence_for_prompt(item) for item in select_evidence_for_prompt(evidence, limit=16)],
                        "output_rules": [
                            "使用中文 Markdown。",
                            "按重要性列出 3 到 6 条事实。",
                            "每条事实必须引用 evidence id。",
                            "不得写买入、卖出、目标价、仓位、看多看空建议。",
                            "末尾不要生成投资建议，只保留事实整理。",
                        ],
                    },
                    ensure_ascii=False,
                ),
            ),
        ]
        output = self._structured.invoke(messages)
        if isinstance(output, PremarketLLMOutput):
            return output
        return PremarketLLMOutput.model_validate(output)


def render_fact_only_brief(
    *,
    stock_context: StockContext,
    window: PremarketWindow,
    llm_markdown: str,
    analysis: NewsAnalysis,
    evidence: Sequence[Evidence],
    warnings: Sequence[str],
) -> str:
    source_evidence = select_evidence_for_sources(evidence, analysis, limit=8)
    source_lines = [
        f"- {item.id} | {item.source} | {item.title}" + (f" | {item.url}" if item.url else "")
        for item in source_evidence
    ]
    warning_lines = [f"- {warning}" for warning in warnings] or ["- 暂无采集降级告警。"]
    themes = _display_themes(stock_context)
    event_count = len(analysis.key_events)
    sections = [
        f"# {stock_context.name}盘前消息",
        f"窗口：{window.window_start.isoformat()} -> {window.window_end.isoformat()}",
        llm_markdown.strip(),
        f"## 相关标签\n- {themes}",
        f"## 摘要覆盖\n- 本次基于 {len(evidence)} 条公开证据整理，识别 {event_count} 条重点事实。",
        "## 采集状态\n" + "\n".join(warning_lines),
        "## 信息来源\n" + ("\n".join(source_lines) if source_lines else "- 暂无可用来源。"),
        "免责声明：本文为公开信息整理与辅助阅读，不构成投资建议。",
    ]
    return "\n\n".join(sections)


def _display_themes(stock_context: StockContext) -> str:
    candidates = _dedupe_strings([stock_context.industry or "", *stock_context.concepts])
    useful = [item for item in candidates if normalize_context_topic(item)]
    return "、".join(useful[:5]) or stock_context.industry or "暂无明确板块标签"


def select_evidence_for_prompt(evidence: Sequence[Evidence], limit: int = 16) -> list[Evidence]:
    ranked = sorted(evidence, key=_evidence_rank_key, reverse=True)
    selected = ranked[:limit]
    wide_news = next(
        (
            item
            for item in ranked
            if item.source_type in {SourceType.NEWS, SourceType.SOCIAL} and item.relevance_score >= 0.7
        ),
        None,
    )
    selected = _include_evidence_candidate(selected, wide_news, ranked, limit, protected={SourceType.MARKET_DATA})
    return _sort_by_rank(selected, ranked)


def select_evidence_for_sources(evidence: Sequence[Evidence], analysis: NewsAnalysis, limit: int = 8) -> list[Evidence]:
    by_id = {item.id: item for item in evidence}
    referenced = []
    for event in analysis.key_events:
        for evidence_id in event.evidence_ids:
            item = by_id.get(evidence_id)
            if item is not None and all(existing.id != item.id for existing in referenced):
                referenced.append(item)

    ranked = select_evidence_for_prompt(evidence, limit=max(len(evidence), limit))
    output = referenced[:limit]
    for item in ranked:
        if len(output) >= limit:
            break
        if all(existing.id != item.id for existing in output):
            output.append(item)
    return output


def _include_evidence_candidate(
    selected: list[Evidence],
    candidate: Evidence | None,
    ranked: list[Evidence],
    limit: int,
    *,
    protected: set[SourceType],
) -> list[Evidence]:
    if candidate is None or any(item.id == candidate.id for item in selected):
        return selected
    if len(selected) < limit:
        return [*selected, candidate]
    replaceable = [index for index, item in enumerate(selected) if item.source_type not in protected]
    if not replaceable:
        replaceable = list(range(len(selected)))
    replace_index = min(replaceable, key=lambda index: (_evidence_rank_score(selected[index]), -_rank_position(selected[index], ranked)))
    output = list(selected)
    output[replace_index] = candidate
    return output


def _sort_by_rank(selected: list[Evidence], ranked: list[Evidence]) -> list[Evidence]:
    return sorted(selected, key=lambda item: _rank_position(item, ranked))


def _rank_position(evidence: Evidence, ranked: Sequence[Evidence]) -> int:
    for index, item in enumerate(ranked):
        if item.id == evidence.id:
            return index
    return len(ranked)


def _evidence_rank_key(evidence: Evidence) -> tuple[float, datetime]:
    return (_evidence_rank_score(evidence), evidence.published_at or evidence.fetched_at)


def _evidence_rank_score(evidence: Evidence) -> float:
    return evidence.relevance_score * 0.6 + evidence.credibility_score * 0.4


def _dedupe_strings(values: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    output = []
    for value in values:
        item = value.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        output.append(item)
    return output


def sanitize_investment_advice(markdown: str) -> str:
    cleaned = markdown
    patterns = [
        r"建议\s*(买入|卖出|增持|减持|持有)[，,。；;\s]*",
        r"目标价\s*[0-9]+(?:\.[0-9]+)?\s*元?[，,。；;\s]*",
        r"(可考虑|适合|不适合)\s*(买入|卖出|加仓|减仓|建仓|清仓).*?[。；;\n]",
        r"(看多|看空|强烈推荐|推荐关注)[，,。；;\s]*",
    ]
    for pattern in patterns:
        cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
    if "不构成投资建议" not in cleaned:
        cleaned = cleaned.rstrip() + "\n\n> 本段仅整理公开信息，不构成投资建议。"
    return cleaned


def _evidence_for_prompt(evidence: Evidence) -> dict:
    return {
        "id": evidence.id,
        "source": evidence.source,
        "source_type": evidence.source_type,
        "title": evidence.title,
        "text": evidence.text[:800],
        "url": evidence.url,
        "published_at": evidence.published_at.isoformat() if evidence.published_at else None,
        "credibility_score": evidence.credibility_score,
        "relevance_score": evidence.relevance_score,
    }
