from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from typing import Annotated, Callable
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import StreamingResponse

from market_pulse_agents.config.settings import Settings
from market_pulse_agents.repositories.supabase import SupabaseRestClient, SupabaseRestError
from market_pulse_agents.repositories.collection_batch import CollectionBatchConflictError
from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.job import PremarketRunRequest, PremarketRunResult
from market_pulse_agents.schemas.chat import AgentChatRequest, AgentChatResponse
from market_pulse_agents.schemas.rag import RAGChunk, RAGDocument, RAGIngestionSummary, RAGKnowledgeBase, RAGSearchResponse, RAGStatus, RAGTrace
from market_pulse_agents.schemas.collection_batch import CollectionBatch, CollectionBatchDetail
from market_pulse_agents.schemas.stock import BoardRef, StockContext
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse
from market_pulse_agents.schemas.user_portal import (
    NotificationSettings,
    NotificationSettingsUpdate,
    PremarketToday,
    RunWatchlistRequest,
    StockSearchResult,
    WatchlistCreate,
    WatchlistItem,
)
from market_pulse_agents.services.user_portal import (
    MarketStockSearchService,
    UserPortalConfigurationError,
    UserPortalFactory,
    create_supabase_user_portal_factory,
)
from market_pulse_agents.repositories.rag import SupabaseRAGRepository
from market_pulse_agents.services.embeddings import create_embedding_provider
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.services.rerankers import create_reranker
from market_pulse_agents.services.rag_trace import default_rag_trace_store
from market_pulse_agents.services.chat_agent import ChatAgentService
from market_pulse_agents.tools.stock_context.service import normalize_stock_code
from market_pulse_agents.workflows.premarket_workflow import PremarketWorkflow

logger = logging.getLogger(__name__)


def create_router(
    workflow: PremarketWorkflow | None,
    *,
    settings: Settings | None = None,
    user_portal_factory: UserPortalFactory | None = None,
    rag_service_factory: Callable[[str], RAGService] | None = None,
) -> APIRouter:
    router = APIRouter()
    settings = settings or Settings.from_env()
    stock_search = MarketStockSearchService()

    @router.get("/health")
    @router.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/api/premarket/run", response_model=PremarketRunResult)
    async def run_premarket_job(request: PremarketRunRequest) -> PremarketRunResult:
        if workflow is None:
            raise HTTPException(status_code=503, detail="Premarket workflow is not configured")
        return await workflow.run(
            stock_code=request.stock_code,
            trading_date=request.trading_date,
            stock_context=_request_stock_context(request),
        )

    @router.get("/api/market/stocks/search", response_model=list[StockSearchResult])
    async def search_market_stocks(
        q: Annotated[str, Query(min_length=1)],
        limit: Annotated[int, Query(ge=1, le=20)] = 8,
    ) -> list[StockSearchResult]:
        return await asyncio.to_thread(stock_search.search, q, limit)

    @router.get("/api/debug/evidence", response_model=list[Evidence])
    async def list_debug_evidence(
        stock_code: str | None = None,
        source: str | None = None,
        q: str | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 200,
    ) -> list[Evidence]:
        if workflow is None:
            return []
        rows = workflow.list_evidence()
        if stock_code:
            code = normalize_stock_code(stock_code)
            rows = [item for item in rows if code in item.stock_codes]
        if source:
            source_keyword = source.strip().lower()
            rows = [item for item in rows if source_keyword in item.source.lower()]
        if q:
            keyword = q.strip().lower()
            rows = [
                item
                for item in rows
                if keyword in item.title.lower()
                or keyword in item.text.lower()
                or keyword in item.source.lower()
                or any(keyword in code.lower() for code in item.stock_codes)
            ]
        rows.sort(key=lambda item: item.fetched_at, reverse=True)
        return rows[:limit]

    @router.post("/api/debug/source-collection", response_model=SourceCollectionDebugResponse)
    @router.post("/api/debug/crawler/sources", response_model=SourceCollectionDebugResponse)
    async def debug_source_collection(
        request: PremarketRunRequest,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> SourceCollectionDebugResponse:
        _bearer_token(token)
        if workflow is None or not hasattr(workflow, "debug_collect_sources"):
            raise HTTPException(status_code=503, detail="Source collection workflow is not configured")
        try:
            return await workflow.debug_collect_sources(
                stock_code=request.stock_code,
                trading_date=request.trading_date,
                stock_context=_request_stock_context(request),
            )
        except Exception as exc:  # noqa: BLE001 - debug endpoint must expose a useful diagnostic
            logger.exception("Source collection debug failed")
            raise HTTPException(status_code=500, detail=f"新闻采集调试失败：{type(exc).__name__}: {exc}") from exc

    @router.post("/api/debug/source-collection/all", response_model=SourceCollectionDebugResponse)
    @router.post("/api/debug/source-collection/watchlist", response_model=SourceCollectionDebugResponse)
    @router.post("/api/debug/crawler/watchlist-sources", response_model=SourceCollectionDebugResponse)
    async def debug_watchlist_source_collection(
        request: RunWatchlistRequest,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> SourceCollectionDebugResponse:
        portal = _portal(token, user_portal_factory, settings, workflow)
        return await _call_portal(portal.debug_collect_watchlist(request))

    @router.get("/api/debug/source-collection/batches/{batch_id}", response_model=CollectionBatchDetail)
    async def get_collection_batch(
        batch_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> CollectionBatchDetail:
        portal = _portal(token, user_portal_factory, settings, workflow)
        return await _call_portal(portal.get_collection_batch(batch_id))

    @router.post("/api/debug/source-collection/batches/{batch_id}/ingest", response_model=CollectionBatch)
    async def ingest_collection_batch(
        batch_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> CollectionBatch:
        portal = _portal(token, user_portal_factory, settings, workflow)
        return await _call_portal(portal.ingest_collection_batch(batch_id))

    @router.get("/api/rag/knowledge-bases", response_model=list[RAGKnowledgeBase])
    async def list_rag_knowledge_bases(token: Annotated[str, Header(alias="Authorization")] = "") -> list[RAGKnowledgeBase]:
        service = _rag(token, rag_service_factory, settings)
        return await _call_rag(asyncio.to_thread(service.repository.list_knowledge_bases))

    @router.get("/api/debug/rag/status", response_model=RAGStatus)
    async def get_rag_status(token: Annotated[str, Header(alias="Authorization")] = "") -> RAGStatus:
        _bearer_token(token)
        try:
            service = _rag(token, rag_service_factory, settings)
            knowledge_bases = await asyncio.to_thread(service.repository.list_knowledge_bases)
            hybrid_ready = await asyncio.to_thread(service.repository.check_hybrid_search_ready)
            embeddings = getattr(service, "embeddings", None)
            return RAGStatus(
                embedding_provider=settings.embedding_provider,
                embedding_model=getattr(embeddings, "model", settings.embedding_model),
                embedding_dimensions=getattr(embeddings, "dimensions", settings.embedding_dimensions),
                reranker_provider=settings.reranker_provider,
                reranker_model=getattr(getattr(service, "reranker", None), "model", settings.reranker_model),
                top_k=settings.rag_top_k,
                candidate_k=settings.rag_candidate_k,
                similarity_threshold=settings.rag_similarity_threshold,
                database_available=True,
                hybrid_search_available=hybrid_ready,
                knowledge_base_count=len(knowledge_bases),
            )
        except (HTTPException, SupabaseRestError, ValueError) as exc:
            error = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return RAGStatus(
                embedding_provider=settings.embedding_provider,
                embedding_model=settings.embedding_model,
                embedding_dimensions=settings.embedding_dimensions,
                reranker_provider=settings.reranker_provider,
                reranker_model=settings.reranker_model,
                top_k=settings.rag_top_k,
                candidate_k=settings.rag_candidate_k,
                similarity_threshold=settings.rag_similarity_threshold,
                database_available=False,
                hybrid_search_available=False,
                error=error,
            )

    @router.get("/api/rag/knowledge-bases/{knowledge_base_id}/documents", response_model=list[RAGDocument])
    async def list_rag_documents(
        knowledge_base_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
        q: str | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> list[RAGDocument]:
        service = _rag(token, rag_service_factory, settings)
        return await _call_rag(asyncio.to_thread(service.repository.list_documents, knowledge_base_id, q, limit))

    @router.get("/api/rag/documents/{document_id}/chunks", response_model=list[RAGChunk])
    async def list_rag_document_chunks(
        document_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
        limit: Annotated[int, Query(ge=1, le=500)] = 500,
    ) -> list[RAGChunk]:
        service = _rag(token, rag_service_factory, settings)
        return await _call_rag(asyncio.to_thread(service.repository.list_document_chunks, document_id, limit))

    @router.get("/api/rag/search", response_model=RAGSearchResponse)
    async def search_rag(
        q: Annotated[str, Query(min_length=1)],
        token: Annotated[str, Header(alias="Authorization")] = "",
        stock_code: str | None = None,
        knowledge_base_id: str | None = None,
        limit: Annotated[int, Query(ge=1, le=50)] = 8,
    ) -> RAGSearchResponse:
        service = _rag(token, rag_service_factory, settings)
        trace_id = str(uuid4())
        default_rag_trace_store.start(trace_id, stock_code=stock_code)
        return await _call_rag(
            asyncio.to_thread(
                service.search,
                q,
                trace_id,
                stock_code=stock_code,
                knowledge_base_id=knowledge_base_id,
                top_k=limit,
            )
        )

    @router.post("/api/agent/chat", response_model=AgentChatResponse)
    async def chat_with_agent(
        request: AgentChatRequest,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> AgentChatResponse:
        service = _rag(token, rag_service_factory, settings)
        trace_id = str(uuid4())
        default_rag_trace_store.start(trace_id, stock_code=request.stock_code)
        agent = ChatAgentService(service, settings, default_rag_trace_store)
        return await _call_rag(asyncio.to_thread(agent.run, request, trace_id))

    @router.post("/api/agent/chat/stream")
    async def stream_chat_with_agent(
        request: AgentChatRequest,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> StreamingResponse:
        """Stream high-level, evidence-based progress while the chat request runs."""
        service = _rag(token, rag_service_factory, settings)
        trace_id = str(uuid4())
        default_rag_trace_store.start(trace_id, stock_code=request.stock_code)
        agent = ChatAgentService(service, settings, default_rag_trace_store)

        async def event_stream():
            loop = asyncio.get_running_loop()
            queue: asyncio.Queue[dict[str, object] | None] = asyncio.Queue()

            def publish(event: dict[str, object]) -> None:
                loop.call_soon_threadsafe(queue.put_nowait, event)

            async def run_agent() -> None:
                try:
                    result = await asyncio.to_thread(agent.run, request, trace_id, publish)
                    publish({"type": "result", "result": result.model_dump(mode="json")})
                except SupabaseRestError as exc:
                    publish({"type": "error", "message": exc.message})
                except Exception as exc:  # noqa: BLE001 - the stream must end with a user-readable error event
                    logger.exception("Streaming agent chat failed")
                    publish({"type": "error", "message": f"Agent 请求失败：{type(exc).__name__}: {exc}"})
                finally:
                    loop.call_soon_threadsafe(queue.put_nowait, None)

            task = asyncio.create_task(run_agent())
            try:
                while True:
                    event = await queue.get()
                    if event is None:
                        break
                    yield _sse_event(event)
            finally:
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.post("/api/rag/knowledge-bases/{knowledge_base_id}/reindex", response_model=RAGIngestionSummary)
    async def reindex_rag_knowledge_base(
        knowledge_base_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
        limit: Annotated[int, Query(ge=1, le=500)] = 500,
    ) -> RAGIngestionSummary:
        service = _rag(token, rag_service_factory, settings)
        trace_id = str(uuid4())
        default_rag_trace_store.start(trace_id)
        return await _call_rag(
            asyncio.to_thread(
                service.reindex_knowledge_base,
                knowledge_base_id,
                trace_id,
                limit=limit,
            )
        )

    @router.get("/api/debug/rag/traces/{trace_id}", response_model=RAGTrace)
    async def get_rag_trace(trace_id: str, token: Annotated[str, Header(alias="Authorization")] = "") -> RAGTrace:
        _bearer_token(token)
        trace = default_rag_trace_store.get(trace_id)
        if trace is None:
            raise HTTPException(status_code=404, detail="RAG trace not found or expired")
        return trace

    @router.get("/api/watchlist", response_model=list[WatchlistItem])
    @router.get("/api/crawler/watchlist", response_model=list[WatchlistItem])
    async def list_watchlist(token: Annotated[str, Header(alias="Authorization")] = "") -> list[WatchlistItem]:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).list_watchlist())

    @router.post("/api/watchlist", response_model=WatchlistItem)
    @router.post("/api/crawler/watchlist", response_model=WatchlistItem)
    async def add_watchlist_stock(
        payload: WatchlistCreate,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> WatchlistItem:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).add_watchlist(payload))

    @router.delete("/api/watchlist/{item_id}")
    @router.delete("/api/crawler/watchlist/{item_id}")
    async def delete_watchlist_stock(
        item_id: str,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> dict[str, str]:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).delete_watchlist(item_id))

    @router.get("/api/premarket/today", response_model=PremarketToday)
    @router.get("/api/crawler/today", response_model=PremarketToday)
    async def get_premarket_today(
        token: Annotated[str, Header(alias="Authorization")] = "",
        trading_date: date | None = None,
    ) -> PremarketToday:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).get_today(trading_date))

    @router.post("/api/premarket/run-watchlist", response_model=PremarketToday)
    @router.post("/api/crawler/run", response_model=PremarketToday)
    async def run_watchlist(
        payload: RunWatchlistRequest,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> PremarketToday:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).run_watchlist(payload))

    @router.put("/api/notification-settings", response_model=NotificationSettings)
    @router.put("/api/crawler/notification-settings", response_model=NotificationSettings)
    async def update_notification_settings(
        payload: NotificationSettingsUpdate,
        token: Annotated[str, Header(alias="Authorization")] = "",
    ) -> NotificationSettings:
        return await _call_portal(_portal(token, user_portal_factory, settings, workflow).update_notification_settings(payload))

    return router


def _portal(
    authorization_header: str,
    factory: UserPortalFactory | None,
    settings: Settings,
    workflow: PremarketWorkflow | None,
):
    token = _bearer_token(authorization_header)
    try:
        resolved_factory = factory or create_supabase_user_portal_factory(settings, workflow)
        return resolved_factory(token)
    except UserPortalConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SupabaseRestError as exc:
        status_code = exc.status_code if 400 <= exc.status_code < 500 else 502
        raise HTTPException(status_code=status_code, detail=exc.message) from exc


def _rag(
    authorization_header: str,
    factory: Callable[[str], RAGService] | None,
    settings: Settings,
) -> RAGService:
    token = _bearer_token(authorization_header)
    if factory is not None:
        return factory(token)
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(status_code=503, detail="Supabase is not configured")
    try:
        client = SupabaseRestClient(
            supabase_url=settings.supabase_url,
            anon_key=settings.supabase_anon_key,
            user_token=token,
        )
        return RAGService(
            SupabaseRAGRepository(client),
            create_embedding_provider(settings),
            reranker=create_reranker(settings),
            top_k=settings.rag_top_k,
            candidate_k=settings.rag_candidate_k,
            similarity_threshold=settings.rag_similarity_threshold,
        )
    except (ValueError, SupabaseRestError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


async def _call_portal(coro):
    try:
        return await coro
    except CollectionBatchConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UserPortalConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SupabaseRestError as exc:
        status_code = exc.status_code if 400 <= exc.status_code < 500 else 502
        raise HTTPException(status_code=status_code, detail=exc.message) from exc
    except Exception as exc:  # noqa: BLE001 - expose a useful local diagnostic instead of a blank 500
        logger.exception("Unhandled user portal request error")
        detail = str(exc)
        if "余额不足" in detail or "Insufficient Balance" in detail:
            raise HTTPException(status_code=402, detail=detail) from exc
        raise HTTPException(
            status_code=500,
            detail=f"盘前任务执行失败：{type(exc).__name__}: {exc}",
        ) from exc


async def _call_rag(coro):
    try:
        return await coro
    except SupabaseRestError as exc:
        status_code = exc.status_code if 400 <= exc.status_code < 500 else 502
        raise HTTPException(status_code=status_code, detail=exc.message) from exc


def _bearer_token(authorization_header: str) -> str:
    scheme, _, value = authorization_header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise HTTPException(status_code=401, detail="Missing bearer token")
    return value.strip()


def _sse_event(payload: dict[str, object]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _request_stock_context(request: PremarketRunRequest) -> StockContext | None:
    themes = _dedupe([*request.concepts, *request.themes])
    aliases = _dedupe(request.aliases)
    name = (request.stock_name or "").strip()
    if not name and not themes and not aliases:
        return None

    code = normalize_stock_code(request.stock_code)
    boards = [BoardRef(name=theme, type="concept") for theme in themes]
    return StockContext(
        code=code,
        name=name or code,
        aliases=aliases,
        industry=themes[0] if themes else None,
        concepts=themes,
        boards=boards,
        search_queries=_dedupe([name, f"{code} {name}" if name else "", *(f"{theme} {name or code}" for theme in themes)]),
    )


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    output = []
    for value in values:
        item = value.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        output.append(item)
    return output
