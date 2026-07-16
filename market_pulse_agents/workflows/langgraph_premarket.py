from __future__ import annotations

import json
import re
import asyncio
from collections.abc import Sequence
from datetime import date, datetime, timezone
from typing import Protocol, TypedDict
from uuid import uuid4
from zoneinfo import ZoneInfo

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from market_pulse_agents.jobs.calendar import calculate_premarket_window
from market_pulse_agents.repositories.evidence_repository import EvidenceRepository, InMemoryEvidenceRepository
from market_pulse_agents.schemas.analysis import KeyEvent, NewsAnalysis
from market_pulse_agents.schemas.evidence import Evidence, EvidenceDraft, SourceType
from market_pulse_agents.schemas.job import PremarketRunResult, PremarketWindow
from market_pulse_agents.schemas.rag import RAGIngestionSummary
from market_pulse_agents.schemas.push import PushMessage, PushSource
from market_pulse_agents.schemas.stock import StockContext
from market_pulse_agents.schemas.source_debug import (
    SourceCollectionDebugResponse,
    SourceDebugItem,
    SourceDebugRecord,
)
from market_pulse_agents.tools.base import SourceTool, ToolRunContext
from market_pulse_agents.tools.finance_news.relevance import normalize_context_topic, row_matches_context
from market_pulse_agents.tools.stock_context.service import StockContextService
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.services.rag_trace import default_rag_trace_store


class PremarketLLMOutput(BaseModel):
    title: str
    analysis: NewsAnalysis
    factual_markdown: str = Field(description="Fact-only markdown summary with source references.")


class EvidenceRoute(BaseModel):
    evidence_id: str
    stock_codes: list[str] = Field(default_factory=list)
    reason: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class EvidenceRoutingOutput(BaseModel):
    routes: list[EvidenceRoute] = Field(default_factory=list)


class PremarketBatchRunResult(BaseModel):
    trace_id: str
    trading_date: date
    window: PremarketWindow
    results: dict[str, PremarketRunResult] = Field(default_factory=dict)
    evidence: list[Evidence] = Field(default_factory=list)
    source_debug: list[SourceDebugRecord] = Field(default_factory=list)
    assignments: dict[str, list[str]] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)


class PremarketLLM(Protocol):
    def summarize(
        self,
        stock_context: StockContext,
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> PremarketLLMOutput:
        ...

    def route_evidence(
        self,
        stocks: Sequence[StockContext],
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> EvidenceRoutingOutput:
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
    rag_service: RAGService | None
    rag_trace_id: str | None
    rag_ingestion: RAGIngestionSummary | None
    source_debug: list[SourceDebugRecord]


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
        if llm is None:
            raise ValueError("llm is required; configure an LLM provider before creating the workflow")
        self._llm = llm
        self._stock_context_service = stock_context_service or StockContextService()
        self._tz = tz or ZoneInfo("Asia/Shanghai")
        self._graph = create_premarket_graph(self)

    async def run(
        self,
        stock_code: str,
        trading_date: date | None = None,
        stock_context: StockContext | None = None,
        rag_service: RAGService | None = None,
    ) -> PremarketRunResult:
        state = await self._graph.ainvoke(
            {
                "stock_code": stock_code,
                "trading_date": trading_date,
                "provided_stock_context": stock_context,
                "warnings": [],
                "evidence": [],
                "rag_service": rag_service,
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
            rag_trace_id=state.get("rag_trace_id"),
        )

    async def run_batch(
        self,
        stocks: Sequence[StockContext],
        trading_date: date | None = None,
        rag_service: RAGService | None = None,
    ) -> PremarketBatchRunResult:
        collection = await self._collect_and_route_batch(stocks, trading_date)
        results: dict[str, PremarketRunResult] = {}
        for stock in stocks:
            stock_evidence = [item for item in collection.evidence if stock.code in item.stock_codes]
            results[stock.code] = await self._run_from_evidence(
                stock,
                collection.window.trading_date,
                stock_evidence,
                collection.warnings,
                rag_service,
            )
        return collection.model_copy(update={"results": results})

    async def debug_collect_watchlist(
        self,
        stocks: Sequence[StockContext],
        trading_date: date | None = None,
    ) -> SourceCollectionDebugResponse:
        collection = await self._collect_and_route_batch(
            stocks,
            trading_date,
            allow_routing_failure=True,
            route_with_llm=False,
        )
        return SourceCollectionDebugResponse(
            trace_id=collection.trace_id,
            watchlist=list(stocks),
            trading_date=collection.trading_date,
            window=collection.window,
            sources=collection.source_debug,
            evidence=collection.evidence,
            assignments=collection.assignments,
            agent_used=False,
            warnings=collection.warnings,
        )

    async def _run_from_evidence(
        self,
        stock: StockContext,
        trading_date: date,
        evidence: Sequence[Evidence],
        warnings: Sequence[str],
        rag_service: RAGService | None,
    ) -> PremarketRunResult:
        state = await self.prepare_context(
            {
                "stock_code": stock.code,
                "trading_date": trading_date,
                "provided_stock_context": stock,
                "warnings": list(warnings),
                "evidence": list(evidence),
                "rag_service": rag_service,
            }
        )
        default_rag_trace_store.record(
            state["tool_ctx"].trace_id,
            "collect_sources",
            "completed",
            input_summary={"mode": "watchlist_batch"},
            output_summary={"evidence_count": len(evidence)},
        )
        state = await self.persist_rag_documents(state)
        state = await self.retrieve_rag_context(state)
        state = await self.summarize_with_llm(state)
        state = await self.compliance_check(state)
        state = await self.write_brief(state)
        final_evidence = state.get("evidence", [])
        final_warnings = state.get("warnings", [])
        return PremarketRunResult(
            status="completed" if final_evidence else "degraded",
            stock_code=stock.code,
            trading_date=trading_date,
            window=state["window"],
            evidence=final_evidence,
            warnings=final_warnings,
            brief=state.get("brief"),
            rag_trace_id=state.get("rag_trace_id"),
        )

    async def _collect_and_route_batch(
        self,
        stocks: Sequence[StockContext],
        trading_date: date | None,
        allow_routing_failure: bool = False,
        route_with_llm: bool = True,
    ) -> PremarketBatchRunResult:
        target_date = trading_date or date.today()
        window = calculate_premarket_window(target_date, tz=self._tz)
        trace_id = str(uuid4())
        batch_ctx = ToolRunContext(
            trace_id=trace_id,
            window_start=window.window_start,
            window_end=window.window_end,
            stock_context=None,
        )
        drafts: list[EvidenceDraft] = []
        warnings: list[str] = []
        source_debug: list[SourceDebugRecord] = []
        for tool in self._tools:
            aggregate_drafts: list[EvidenceDraft] = []
            aggregate_results = []
            if hasattr(tool, "run_all") and (getattr(tool, "scope", "stock") == "global" or not stocks):
                try:
                    aggregate_results.append(await tool.run_all(batch_ctx))
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"{tool.name}: exception {exc}")
            elif stocks:
                for stock in stocks:
                    stock_ctx = ToolRunContext(
                        trace_id=trace_id,
                        window_start=window.window_start,
                        window_end=window.window_end,
                        stock_context=stock,
                    )
                    try:
                        aggregate_results.append(await tool.run({"stock_code": stock.code}, stock_ctx))
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"{tool.name}/{stock.code}: exception {exc}")
            else:
                continue
            for result in aggregate_results:
                if not result.ok:
                    message = result.error.message if result.error else "unknown error"
                    warnings.append(f"{result.source}: {message}")
                    continue
                aggregate_drafts.extend(result.data or [])
            drafts.extend(aggregate_drafts)
            source_debug.append(_aggregate_source_debug(tool, aggregate_results, aggregate_drafts))

        temporary_evidence = InMemoryEvidenceRepository().upsert_many(drafts)
        direct = [item for item in temporary_evidence if item.stock_codes]
        global_evidence = [item for item in temporary_evidence if not item.stock_codes]
        routing_candidates = _select_routing_candidates(stocks, global_evidence) if route_with_llm else []
        routes = EvidenceRoutingOutput()
        if route_with_llm and routing_candidates:
            try:
                routes = self._llm.route_evidence(stocks, routing_candidates, window)
            except Exception as exc:  # noqa: BLE001 - debug collection must preserve full source output
                message = _llm_failure_message(exc)
                if not allow_routing_failure:
                    raise RuntimeError(message) from exc
                warnings.append(message)
        valid_codes = {stock.code for stock in stocks}
        routed_codes = {
            route.evidence_id: [code for code in route.stock_codes if code in valid_codes]
            for route in routes.routes
        }
        routed_drafts = [
            EvidenceDraft.model_validate(
                {
                    **item.model_dump(exclude={"id", "fetched_at", "hash"}),
                    "stock_codes": routed_codes.get(item.id, item.stock_codes),
                }
            )
            for item in [*direct, *global_evidence]
            if not route_with_llm or item.stock_codes or routed_codes.get(item.id)
        ]
        evidence = self._repository.upsert_many(routed_drafts)
        assignments = {item.id: list(item.stock_codes) for item in evidence}
        source_debug = _attach_routed_codes(source_debug, evidence)
        default_rag_trace_store.start(trace_id, stock_code="watchlist", trading_date=target_date.isoformat())
        default_rag_trace_store.record(
            trace_id,
            "collect_watchlist_sources",
            "completed",
            input_summary={"stock_count": len(stocks), "tool_count": len(self._tools)},
            output_summary={
                "global_evidence_count": len(global_evidence),
                "routing_candidate_count": len(routing_candidates),
                "agent_used": route_with_llm,
                "evidence_count": len(evidence),
                "assignment_count": len(assignments),
            },
        )
        return PremarketBatchRunResult(
            trace_id=trace_id,
            trading_date=target_date,
            window=window,
            evidence=evidence,
            source_debug=source_debug,
            assignments=assignments,
            warnings=warnings,
        )

    def list_evidence(self) -> list[Evidence]:
        return self._repository.list_all()

    async def debug_collect_sources(
        self,
        stock_code: str,
        trading_date: date | None = None,
        stock_context: StockContext | None = None,
    ) -> SourceCollectionDebugResponse:
        state = await self.prepare_context(
            {
                "stock_code": stock_code,
                "trading_date": trading_date,
                "provided_stock_context": stock_context,
                "warnings": [],
                "evidence": [],
            }
        )
        state = await self.collect_sources(state)
        return SourceCollectionDebugResponse(
            trace_id=state["tool_ctx"].trace_id,
            stock_code=state["stock_context"].code,
            trading_date=state["window"].trading_date,
            window=state["window"],
            sources=state.get("source_debug", []),
            evidence=state.get("evidence", []),
            warnings=state.get("warnings", []),
        )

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
        default_rag_trace_store.start(
            tool_ctx.trace_id,
            stock_code=stock_context.code,
            trading_date=window.trading_date.isoformat(),
        )
        default_rag_trace_store.record(
            tool_ctx.trace_id,
            "prepare_context",
            "completed",
            input_summary={"stock_code": state["stock_code"]},
            output_summary={"window_start": window.window_start.isoformat(), "window_end": window.window_end.isoformat()},
        )
        return {
            **state,
            "stock_context": stock_context,
            "window": window,
            "tool_ctx": tool_ctx,
            "rag_trace_id": tool_ctx.trace_id,
        }

    async def collect_sources(self, state: PremarketGraphState) -> PremarketGraphState:
        tool_ctx = state["tool_ctx"]
        outcomes = []
        source_debug: list[SourceDebugRecord] = []
        for tool in self._tools:
            try:
                result = await tool.run({"stock_code": state["stock_context"].code}, tool_ctx)
            except Exception as exc:  # noqa: BLE001 - source failures must degrade the job
                record = SourceDebugRecord(
                    tool_name=tool.name,
                    source=tool.name,
                    description=tool.description,
                    status="failed",
                    error_code="exception",
                    error_message=str(exc),
                )
                source_debug.append(record)
                default_rag_trace_store.record(
                    tool_ctx.trace_id,
                    f"source:{tool.name}",
                    "failed",
                    input_summary=_source_debug_input(tool_ctx),
                    output_summary=record.model_dump(mode="json"),
                    error=str(exc),
                )
                outcomes.append(f"{tool.name}: exception {exc}")
                continue
            drafts = result.data or []
            record = SourceDebugRecord(
                tool_name=tool.name,
                source=result.source,
                description=tool.description,
                status="completed" if drafts else "empty",
                returned_count=len(drafts),
                raw_count=result.meta.raw_count if result.meta else None,
                matched_count=result.meta.matched_count if result.meta else None,
                filtered_count=result.meta.filtered_count if result.meta else None,
                filter_strategy=result.meta.filter_strategy if result.meta else None,
                items=[
                    SourceDebugItem(
                        title=item.title,
                        source_type=item.source_type.value,
                        url=item.url,
                        published_at=item.published_at,
                        stock_codes=item.stock_codes,
                        text_preview=item.text[:320],
                        relevance_score=item.relevance_score,
                        credibility_score=item.credibility_score,
                    )
                    for item in drafts
                ],
                meta=result.meta.model_dump(mode="json") if result.meta else {},
                error_code=result.error.code if result.error else None,
                error_message=result.error.message if result.error else None,
            )
            source_debug.append(record)
            default_rag_trace_store.record(
                tool_ctx.trace_id,
                f"source:{tool.name}",
                "completed" if result.ok else "failed",
                input_summary=_source_debug_input(tool_ctx),
                output_summary=record.model_dump(mode="json"),
                error=result.error.message if result.error else None,
            )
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
        default_rag_trace_store.record(
            tool_ctx.trace_id,
            "collect_sources",
            "completed",
            input_summary={"tool_count": len(self._tools)},
            output_summary={
                "evidence_count": len(evidence),
                "warning_count": len(warnings),
                "sources": [item.model_dump(mode="json") for item in source_debug],
            },
        )
        return {
            **state,
            "evidence": evidence,
            "warnings": [*state.get("warnings", []), *warnings],
            "source_debug": source_debug,
        }

    async def persist_rag_documents(self, state: PremarketGraphState) -> PremarketGraphState:
        service = state.get("rag_service")
        trace_id = state.get("rag_trace_id") or state["tool_ctx"].trace_id
        if service is None:
            default_rag_trace_store.record(trace_id, "persist_documents", "skipped", output_summary={"reason": "rag_service_not_configured"})
            return state
        summary = await asyncio.to_thread(
            service.ingest_evidence,
            state.get("evidence", []),
            trace_id,
            state["stock_context"].code,
        )
        default_rag_trace_store.record(
            trace_id,
            "persist_documents",
            "completed" if summary.status == "completed" else "failed",
            output_summary=summary.model_dump(mode="json"),
            error=summary.error,
        )
        warnings = list(state.get("warnings", []))
        if summary.status != "completed" and summary.error:
            warnings.append(f"RAG 文档入库降级：{summary.error}")
        return {**state, "rag_ingestion": summary, "warnings": warnings}

    async def retrieve_rag_context(self, state: PremarketGraphState) -> PremarketGraphState:
        service = state.get("rag_service")
        trace_id = state.get("rag_trace_id") or state["tool_ctx"].trace_id
        if service is None:
            default_rag_trace_store.record(trace_id, "retrieve_context", "skipped", output_summary={"reason": "rag_service_not_configured"})
            return state
        stock_context = state["stock_context"]
        query = " ".join(
            item
            for item in [stock_context.code, stock_context.name, stock_context.industry, *stock_context.concepts]
            if item
        )
        try:
            response = await asyncio.to_thread(
                service.search,
                query,
                trace_id,
                stock_code=stock_context.code,
                restrict_stock_code=False,
                published_after=state["window"].window_start,
                published_before=state["window"].window_end,
            )
            rag_evidence = [service.match_to_evidence(item, query) for item in response.matches]
            merged = _merge_evidence(state.get("evidence", []), rag_evidence)
            default_rag_trace_store.record(
                trace_id,
                "retrieve_context",
                "completed",
                input_summary={"query": query, "stock_code": stock_context.code},
                output_summary={"match_count": len(response.matches), "evidence_count_after_merge": len(merged)},
            )
            return {**state, "evidence": merged}
        except Exception as exc:  # noqa: BLE001 - RAG availability must be visible without hiding live evidence
            default_rag_trace_store.record(trace_id, "retrieve_context", "failed", error=str(exc))
            return {**state, "warnings": [*state.get("warnings", []), f"RAG 检索降级：{exc}"]}

    async def summarize_with_llm(self, state: PremarketGraphState) -> PremarketGraphState:
        evidence = state.get("evidence", [])
        output = self._llm.summarize(state["stock_context"], evidence, state["window"])
        default_rag_trace_store.record(
            state.get("rag_trace_id") or state["tool_ctx"].trace_id,
            "summarize_with_llm",
            "completed",
            output_summary={"title": output.title, "key_event_count": len(output.analysis.key_events)},
        )
        return {**state, "llm_output": output}

    async def compliance_check(self, state: PremarketGraphState) -> PremarketGraphState:
        markdown = state["llm_output"].factual_markdown
        sanitized = sanitize_investment_advice(markdown)
        default_rag_trace_store.record(
            state.get("rag_trace_id") or state["tool_ctx"].trace_id,
            "compliance_check",
            "completed",
            output_summary={"removed_chars": len(markdown) - len(sanitized)},
        )
        return {**state, "sanitized_markdown": sanitized}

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
        default_rag_trace_store.record(
            state.get("rag_trace_id") or state["tool_ctx"].trace_id,
            "write_brief",
            "completed",
            output_summary={"source_count": len(brief.sources), "markdown_chars": len(brief.markdown)},
        )
        return {**state, "brief": brief}


def create_premarket_graph(workflow: LangGraphPremarketWorkflow | None = None):
    graph = StateGraph(PremarketGraphState)
    graph.add_node("prepare_context", workflow.prepare_context if workflow else _passthrough)
    graph.add_node("collect_sources", workflow.collect_sources if workflow else _passthrough)
    graph.add_node("persist_documents", workflow.persist_rag_documents if workflow else _passthrough)
    graph.add_node("retrieve_context", workflow.retrieve_rag_context if workflow else _passthrough)
    graph.add_node("summarize_with_llm", workflow.summarize_with_llm if workflow else _passthrough)
    graph.add_node("compliance_check", workflow.compliance_check if workflow else _passthrough)
    graph.add_node("write_brief", workflow.write_brief if workflow else _passthrough)
    graph.add_edge(START, "prepare_context")
    graph.add_edge("prepare_context", "collect_sources")
    graph.add_edge("collect_sources", "persist_documents")
    graph.add_edge("persist_documents", "retrieve_context")
    graph.add_edge("retrieve_context", "summarize_with_llm")
    graph.add_edge("summarize_with_llm", "compliance_check")
    graph.add_edge("compliance_check", "write_brief")
    graph.add_edge("write_brief", END)
    return graph.compile()


async def _passthrough(state: PremarketGraphState) -> PremarketGraphState:
    return state


def _aggregate_source_debug(tool, results, drafts: Sequence[EvidenceDraft]) -> SourceDebugRecord:
    metas = [result.meta for result in results if result.meta is not None]
    errors = [result.error for result in results if result.error is not None]
    raw_counts = [meta.raw_count for meta in metas if meta.raw_count is not None]
    matched_counts = [meta.matched_count for meta in metas if meta.matched_count is not None]
    filtered_counts = [meta.filtered_count for meta in metas if meta.filtered_count is not None]
    status = "failed" if results and all(not result.ok for result in results) else "completed" if drafts else "empty"
    request_count = sum(meta.request_count if meta.request_count is not None else 1 for meta in metas)
    complete = all(meta.complete is not False for meta in metas)
    stop_reasons = list(dict.fromkeys(meta.stop_reason for meta in metas if meta.stop_reason))
    return SourceDebugRecord(
        tool_name=tool.name,
        source=results[0].source if results else tool.name,
        description=tool.description,
        status=status,
        returned_count=len(drafts),
        raw_count=sum(raw_counts) if raw_counts else None,
        matched_count=sum(matched_counts) if matched_counts else None,
        filtered_count=sum(filtered_counts) if filtered_counts else None,
        filter_strategy=metas[0].filter_strategy if len(metas) == 1 else "iterate every watchlist stock and aggregate all pages",
        items=[
            SourceDebugItem(
                title=item.title,
                source_type=item.source_type.value,
                url=item.url,
                published_at=item.published_at,
                stock_codes=item.stock_codes,
                text_preview=item.text[:320],
                relevance_score=item.relevance_score,
                credibility_score=item.credibility_score,
            )
            for item in drafts
        ],
        meta={"request_count": request_count, "complete": complete, "stop_reasons": stop_reasons},
        error_code=errors[0].code if errors else None,
        error_message="; ".join(error.message for error in errors) if errors else None,
    )


def _attach_routed_codes(
    records: Sequence[SourceDebugRecord],
    evidence: Sequence[Evidence],
) -> list[SourceDebugRecord]:
    codes_by_identity = {(item.url or "", item.title): item.stock_codes for item in evidence}
    return [
        record.model_copy(
            update={
                "items": [
                    item.model_copy(update={"stock_codes": codes_by_identity.get((item.url or "", item.title), item.stock_codes)})
                    for item in record.items
                ]
            }
        )
        for record in records
    ]


def _select_routing_candidates(
    stocks: Sequence[StockContext],
    evidence: Sequence[Evidence],
) -> list[Evidence]:
    candidates = []
    for item in evidence:
        row = item.raw_meta or {"title": item.title, "summary": item.text, "topics": item.boards}
        if any(row_matches_context(row, stock) for stock in stocks):
            candidates.append(item)
    return candidates


def _llm_failure_message(exc: Exception) -> str:
    status_code = getattr(exc, "status_code", None)
    message = str(exc)
    if status_code == 402 or "Insufficient Balance" in message:
        return "DeepSeek 余额不足：全量新闻已采集，但 Agent 关联和盘前简报未生成。请充值或更换 DEEPSEEK_API_KEY。"
    return f"LLM 新闻关联失败：{type(exc).__name__}: {exc}"


def _source_debug_input(ctx: ToolRunContext) -> dict[str, str]:
    return {
        "stock_code": ctx.stock_context.code if ctx.stock_context else "",
        "window_start": ctx.window_start.isoformat(),
        "window_end": ctx.window_end.isoformat(),
    }


class OpenAIPremarketLLM:
    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4.1-mini",
        base_url: str | None = None,
        json_mode: bool = False,
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required")
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise RuntimeError("langchain-openai is required when OPENAI_API_KEY is configured") from exc
        kwargs = {"api_key": api_key, "model": model, "temperature": 0}
        if base_url and base_url.strip():
            kwargs["base_url"] = base_url.strip()
        self._json_mode = json_mode
        if json_mode:
            self._chat = ChatOpenAI(
                **kwargs,
                model_kwargs={"response_format": {"type": "json_object"}},
            )
            self._structured = None
        else:
            self._chat = ChatOpenAI(**kwargs)
            self._structured = self._chat.with_structured_output(PremarketLLMOutput)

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
                        "output_schema": PremarketLLMOutput.model_json_schema(),
                        "output_rules": [
                            "Return exactly one valid JSON object with title, analysis, and factual_markdown fields.",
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
        if self._json_mode:
            return PremarketLLMOutput.model_validate(_parse_json_llm_output(self._chat.invoke(messages)))
        output = self._structured.invoke(messages)
        if isinstance(output, PremarketLLMOutput):
            return output
        return PremarketLLMOutput.model_validate(output)

    def route_evidence(
        self,
        stocks: Sequence[StockContext],
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> EvidenceRoutingOutput:
        routes = []
        for offset in range(0, len(evidence), 60):
            batch = evidence[offset : offset + 60]
            routes.extend(self._route_evidence_batch(stocks, batch, window).routes)
        return EvidenceRoutingOutput(routes=routes)

    def _route_evidence_batch(
        self,
        stocks: Sequence[StockContext],
        evidence: Sequence[Evidence],
        window: PremarketWindow,
    ) -> EvidenceRoutingOutput:
        if not evidence or not stocks:
            return EvidenceRoutingOutput()
        messages = [
            (
                "system",
                "??A??????? Agent????????????????????????"
                "?????????????????????????????????"
                "???????????????????????????????",
            ),
            (
                "user",
                json.dumps(
                    {
                        "window": window.model_dump(mode="json"),
                        "stocks": [stock.model_dump(mode="json") for stock in stocks],
                        "evidence": [_evidence_for_prompt(item) for item in evidence],
                        "output_schema": EvidenceRoutingOutput.model_json_schema(),
                        "output_rules": [
                            "Return exactly one valid JSON object with a routes array.",
                            "Only include evidence that has at least one clearly related watchlist stock.",
                            "stock_codes must only contain codes present in stocks.",
                            "Direct company/code mentions are high confidence; sector-only links require a concrete business-chain reason.",
                            "Do not infer price direction or investment value.",
                        ],
                    },
                    ensure_ascii=False,
                ),
            ),
        ]
        if self._json_mode:
            return EvidenceRoutingOutput.model_validate(_parse_json_llm_output(self._chat.invoke(messages)))
        structured = self._chat.with_structured_output(EvidenceRoutingOutput)
        output = structured.invoke(messages)
        if isinstance(output, EvidenceRoutingOutput):
            return output
        return EvidenceRoutingOutput.model_validate(output)


def _parse_json_llm_output(message: object) -> dict:
    content = getattr(message, "content", message)
    if isinstance(content, list):
        content = "".join(item.get("text", "") if isinstance(item, dict) else str(item) for item in content)
    if not isinstance(content, str) or not content.strip():
        raise ValueError("LLM returned empty JSON content")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        parsed = None
        for index, character in enumerate(content):
            if character != "{":
                continue
            try:
                parsed, _ = decoder.raw_decode(content[index:])
                break
            except json.JSONDecodeError:
                continue
        if parsed is None:
            raise ValueError("LLM returned invalid JSON content")
    if not isinstance(parsed, dict):
        raise ValueError("LLM JSON output must be an object")
    return parsed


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


def _merge_evidence(primary: Sequence[Evidence], additional: Sequence[Evidence]) -> list[Evidence]:
    output: list[Evidence] = []
    seen_ids: set[str] = set()
    seen_keys: set[tuple[str, str]] = set()
    for item in [*primary, *additional]:
        key = (item.title.strip().lower(), (item.url or item.text[:120]).strip().lower())
        if item.id in seen_ids or key in seen_keys:
            continue
        seen_ids.add(item.id)
        seen_keys.add(key)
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
