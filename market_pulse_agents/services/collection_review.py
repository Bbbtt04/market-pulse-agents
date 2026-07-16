from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from market_pulse_agents.repositories.collection_batch import (
    CollectionBatchConflictError,
    SupabaseCollectionBatchRepository,
)
from market_pulse_agents.schemas.collection_batch import CollectionBatch, CollectionBatchDetail
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse
from market_pulse_agents.services.collection_markdown import write_collection_markdown
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.services.event_curation import MarketEventCurator

__all__ = ["CollectionBatchConflictError", "ReviewedCollectionService"]


class ReviewedCollectionService:
    def __init__(
        self,
        repository: SupabaseCollectionBatchRepository,
        rag_service: RAGService,
        curator: MarketEventCurator | None = None,
        markdown_writer: Callable[[SourceCollectionDebugResponse], Path] = write_collection_markdown,
    ) -> None:
        self.repository = repository
        self.rag_service = rag_service
        self.curator = curator or MarketEventCurator()
        self.markdown_writer = markdown_writer

    def stage(self, result: SourceCollectionDebugResponse) -> SourceCollectionDebugResponse:
        markdown_path = self.markdown_writer(result)
        batch = self.repository.create_batch(result)
        workspace_root = Path(__file__).resolve().parents[2]
        try:
            review_markdown_path = markdown_path.relative_to(workspace_root).as_posix()
        except ValueError:
            review_markdown_path = str(markdown_path)
        return result.model_copy(
            update={
                "batch_id": batch.id,
                "batch_status": batch.status,
                "review_markdown_path": review_markdown_path,
            }
        )

    def get_detail(self, batch_id: str) -> CollectionBatchDetail:
        return self.repository.get_batch_detail(batch_id)

    def ingest(self, batch_id: str) -> CollectionBatch:
        current = self.repository.get_batch(batch_id)
        if current.status == "completed":
            return current
        if current.status == "ingesting":
            raise CollectionBatchConflictError("Collection batch is already ingesting")
        self.repository.check_curation_schema_ready()
        claimed = self.repository.claim_batch(batch_id)
        try:
            evidence = self.repository.list_evidence(batch_id)
            curation = self.curator.curate(evidence)
            summary = self.rag_service.ingest_evidence(curation.events, claimed.trace_id)
            if summary.status != "completed":
                return self.repository.fail_batch(
                    batch_id,
                    summary.error or "RAG ingestion did not complete",
                    summary,
                    curated_event_count=curation.event_count,
                    duplicates_removed=curation.duplicates_removed,
                    routine_events_skipped=curation.routine_events_skipped,
                )
            return self.repository.complete_batch(
                batch_id,
                summary,
                curated_event_count=curation.event_count,
                duplicates_removed=curation.duplicates_removed,
                routine_events_skipped=curation.routine_events_skipped,
            )
        except Exception as exc:  # noqa: BLE001 - persist retryable batch failure before returning
            return self.repository.fail_batch(batch_id, str(exc))
