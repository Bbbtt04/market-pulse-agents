from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from typing import Callable

from market_pulse_agents.config.settings import Settings
from market_pulse_agents.repositories.rag import SupabaseRAGRepository
from market_pulse_agents.repositories.collection_batch import SupabaseCollectionBatchRepository
from market_pulse_agents.repositories.supabase import SupabaseRestClient, SupabaseUserRepository
from market_pulse_agents.schemas.user_portal import (
    NotificationSettings,
    NotificationSettingsUpdate,
    PremarketToday,
    RunWatchlistRequest,
    StockSearchResult,
    WatchlistCreate,
    WatchlistItem,
)
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse
from market_pulse_agents.schemas.collection_batch import CollectionBatch, CollectionBatchDetail
from market_pulse_agents.tools.market_data import SinaStockSuggestionProvider
from market_pulse_agents.schemas.stock import BoardRef, StockContext
from market_pulse_agents.tools.stock_context.service import DEFAULT_SEEDS, normalize_stock_code
from market_pulse_agents.workflows.premarket_workflow import PremarketWorkflow
from market_pulse_agents.services.embeddings import create_embedding_provider
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.services.rerankers import create_reranker
from market_pulse_agents.services.collection_review import ReviewedCollectionService


class UserPortalConfigurationError(RuntimeError):
    pass


class MarketStockSearchService:
    def __init__(
        self,
        stocks: list[StockSearchResult] | None = None,
        remote_search: Callable[[str, int], list[StockSearchResult]] | None = None,
    ) -> None:
        self._stocks = stocks if stocks is not None else _default_stock_catalog()
        self._remote_search = remote_search or SinaStockSuggestionProvider().search

    def search(self, query: str, limit: int = 8) -> list[StockSearchResult]:
        keyword = query.strip().lower()
        if not keyword:
            return []
        return _merge_stock_results(
            [*self._search_local(keyword), *self._search_remote(query, limit)],
            limit=limit,
        )

    def _search_local(self, keyword: str) -> list[StockSearchResult]:
        ranked: list[tuple[int, StockSearchResult]] = []
        for stock in self._stocks:
            haystack = [stock.symbol, stock.name, *stock.aliases, *stock.themes]
            lowered = [item.lower() for item in haystack if item]
            if any(item == keyword for item in lowered):
                ranked.append((0, stock))
            elif any(item.startswith(keyword) for item in lowered):
                ranked.append((1, stock))
            elif any(keyword in item for item in lowered):
                ranked.append((2, stock))
        ranked.sort(key=lambda item: (item[0], item[1].symbol))
        return [stock for _, stock in ranked]

    def _search_remote(self, query: str, limit: int) -> list[StockSearchResult]:
        try:
            return self._remote_search(query, limit)
        except Exception:
            return []


class SupabaseUserPortalService:
    def __init__(
        self,
        repository: SupabaseUserRepository,
        workflow: PremarketWorkflow | None,
        rag_service: RAGService | None = None,
        collection_review: ReviewedCollectionService | None = None,
    ) -> None:
        self._repository = repository
        self._workflow = workflow
        self._rag_service = rag_service
        self._collection_review = collection_review

    async def list_watchlist(self) -> list[WatchlistItem]:
        return self._repository.list_watchlist()

    async def add_watchlist(self, payload: WatchlistCreate) -> WatchlistItem:
        normalized = WatchlistCreate(
            symbol=normalize_stock_code(payload.symbol),
            name=payload.name.strip() or normalize_stock_code(payload.symbol),
            aliases=payload.aliases,
            themes=payload.themes,
            enabled=payload.enabled,
        )
        return self._repository.add_watchlist(normalized)

    async def delete_watchlist(self, item_id: str) -> dict[str, str]:
        self._repository.delete_watchlist(item_id)
        return {"status": "ok"}

    async def get_today(self, trading_date: date | None = None) -> PremarketToday:
        target_date = trading_date or date.today()
        watchlist = self._repository.list_watchlist()
        latest_run = self._repository.latest_run(target_date)
        return PremarketToday(
            trading_date=target_date,
            watchlist_count=len(watchlist),
            latest_run=latest_run,
            briefs=self._repository.list_briefs(target_date),
            source_statuses=self._repository.list_source_statuses(latest_run.id if latest_run else None),
            notification_settings=self._repository.get_notification_settings(),
        )

    async def run_watchlist(self, payload: RunWatchlistRequest) -> PremarketToday:
        if self._workflow is None:
            raise UserPortalConfigurationError("Premarket workflow is not configured")

        target_date = payload.trading_date or date.today()
        watchlist = self._repository.list_watchlist()
        if not watchlist:
            return await self.get_today(target_date)

        run = self._repository.create_run(
            {
                "trading_date": target_date,
                "status": "running",
                "stock_count": len(watchlist),
                "brief_count": 0,
                "warning_count": 0,
            }
        )
        brief_count = 0
        warning_count = 0
        source_counts: Counter[str] = Counter()
        run_status = "completed"
        error: str | None = None

        try:
            stock_contexts = [_watchlist_stock_context(item) for item in watchlist]
            if hasattr(self._workflow, "run_batch"):
                batch = await self._workflow.run_batch(
                    stock_contexts,
                    trading_date=target_date,
                    rag_service=self._rag_service,
                )
                run_results = [(item, batch.results[item.symbol]) for item in watchlist]
            else:
                run_results = []
                for item, stock_context in zip(watchlist, stock_contexts, strict=True):
                    run_kwargs = {
                        "stock_code": item.symbol,
                        "trading_date": target_date,
                        "stock_context": stock_context,
                    }
                    if self._rag_service is not None:
                        run_kwargs["rag_service"] = self._rag_service
                    run_results.append((item, await self._workflow.run(**run_kwargs)))

            for item, result in run_results:
                warning_count += len(result.warnings)
                if result.status != "completed":
                    run_status = "degraded"
                for evidence in result.evidence:
                    source_counts[evidence.source] += 1
                if result.brief:
                    brief_count += 1
                    self._repository.add_brief(
                        {
                            "run_id": run.id,
                            "trading_date": target_date,
                            "stock_symbol": item.symbol,
                            "stock_name": item.name or result.brief.stock_name,
                            "title": result.brief.title,
                            "markdown": result.brief.markdown,
                            "evidence": [item.model_dump(mode="json") for item in result.evidence],
                            "warnings": result.warnings,
                            "status": result.status,
                            "generated_at": result.brief.generated_at,
                            "rag_trace_id": result.rag_trace_id,
                        }
                    )
        except Exception as exc:
            run_status = "failed"
            error = str(exc)
            raise
        finally:
            finished_at = datetime.now(timezone.utc)
            updated_run = self._repository.update_run(
                run.id,
                {
                    "status": run_status,
                    "brief_count": brief_count,
                    "warning_count": warning_count,
                    "error": error,
                    "finished_at": finished_at,
                },
            )
            for source, count in source_counts.items():
                self._repository.add_source_status(
                    {
                        "run_id": updated_run.id,
                        "source": source,
                        "status": "completed" if run_status == "completed" else "degraded",
                        "fetched_count": count,
                        "used_count": count,
                    }
                )

        return await self.get_today(target_date)

    async def debug_collect_watchlist(self, payload: RunWatchlistRequest) -> SourceCollectionDebugResponse:
        if self._workflow is None or not hasattr(self._workflow, "debug_collect_watchlist"):
            raise UserPortalConfigurationError("Watchlist source collection workflow is not configured")
        result = await self._workflow.debug_collect_watchlist(
            [],
            trading_date=payload.trading_date,
        )
        if self._collection_review is None:
            raise UserPortalConfigurationError("Collection review service is not configured")
        return self._collection_review.stage(result)

    async def get_collection_batch(self, batch_id: str) -> CollectionBatchDetail:
        if self._collection_review is None:
            raise UserPortalConfigurationError("Collection review service is not configured")
        return self._collection_review.get_detail(batch_id)

    async def ingest_collection_batch(self, batch_id: str) -> CollectionBatch:
        if self._collection_review is None:
            raise UserPortalConfigurationError("Collection review service is not configured")
        return self._collection_review.ingest(batch_id)

    async def update_notification_settings(self, payload: NotificationSettingsUpdate) -> NotificationSettings:
        return self._repository.update_notification_settings(payload)


UserPortalFactory = Callable[[str], SupabaseUserPortalService]


def create_supabase_user_portal_factory(settings: Settings, workflow: PremarketWorkflow | None) -> UserPortalFactory:
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise UserPortalConfigurationError("Supabase is not configured")

    def factory(user_token: str) -> SupabaseUserPortalService:
        client = SupabaseRestClient(
            supabase_url=settings.supabase_url,
            anon_key=settings.supabase_anon_key,
            user_token=user_token,
        )
        rag_service = RAGService(
            SupabaseRAGRepository(client),
            create_embedding_provider(settings),
            reranker=create_reranker(settings),
            top_k=settings.rag_top_k,
            candidate_k=settings.rag_candidate_k,
            similarity_threshold=settings.rag_similarity_threshold,
        )
        collection_review = ReviewedCollectionService(SupabaseCollectionBatchRepository(client), rag_service)
        return SupabaseUserPortalService(
            SupabaseUserRepository(client),
            workflow,
            rag_service,
            collection_review,
        )

    return factory


def _watchlist_stock_context(item: WatchlistItem) -> StockContext:
    themes = [theme.strip() for theme in item.themes if theme.strip()]
    boards = [BoardRef(name=theme, type="concept") for theme in themes]
    industry = themes[0] if themes else None
    return StockContext(
        code=normalize_stock_code(item.symbol),
        name=item.name.strip() or normalize_stock_code(item.symbol),
        aliases=[alias.strip() for alias in item.aliases if alias.strip()],
        industry=industry,
        concepts=themes,
        boards=boards,
        search_queries=_watchlist_search_queries(item, themes),
    )


def _watchlist_search_queries(item: WatchlistItem, themes: list[str]) -> list[str]:
    code = normalize_stock_code(item.symbol)
    name = item.name.strip() or code
    queries = [name, f"{code} {name}", f"{name} 公告", f"{name} 业绩"]
    queries.extend(f"{theme} {name}" for theme in themes[:5])
    queries.extend(f"{name} {word}" for word in ["减持", "监管", "诉讼", "业绩下修"])
    return list(dict.fromkeys(query for query in queries if query.strip()))


def _merge_stock_results(results: list[StockSearchResult], limit: int) -> list[StockSearchResult]:
    seen: set[str] = set()
    merged: list[StockSearchResult] = []
    for stock in results:
        key = normalize_stock_code(stock.symbol)
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(stock)
        if len(merged) >= limit:
            break
    return merged


def _default_stock_catalog() -> list[StockSearchResult]:
    seen: set[str] = set()
    catalog: list[StockSearchResult] = []
    for seed in DEFAULT_SEEDS:
        catalog.append(
            StockSearchResult(
                symbol=seed.code,
                name=seed.name,
                aliases=seed.aliases,
                themes=[item for item in [seed.industry, *seed.concepts] if item],
                market=seed.market,
            )
        )
        seen.add(seed.code)

    extras = [
        StockSearchResult(symbol="002594", name="比亚迪", aliases=["BYD"], themes=["新能源汽车", "动力电池"]),
        StockSearchResult(symbol="000858", name="五粮液", aliases=[], themes=["白酒", "食品饮料"]),
        StockSearchResult(symbol="601318", name="中国平安", aliases=[], themes=["保险", "金融"]),
        StockSearchResult(symbol="600036", name="招商银行", aliases=["招行"], themes=["银行", "金融"]),
        StockSearchResult(symbol="688981", name="中芯国际", aliases=["SMIC"], themes=["半导体", "芯片"]),
        StockSearchResult(symbol="000001", name="平安银行", aliases=[], themes=["银行", "金融"]),
    ]
    for stock in extras:
        if stock.symbol not in seen:
            catalog.append(stock)
    return catalog
