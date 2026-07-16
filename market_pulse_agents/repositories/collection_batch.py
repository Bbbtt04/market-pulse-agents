from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from market_pulse_agents.repositories.supabase import SupabaseRestClient, SupabaseRestError, _first
from market_pulse_agents.schemas.collection_batch import CollectionBatch, CollectionBatchDetail
from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.rag import RAGIngestionSummary
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse


class CollectionBatchConflictError(RuntimeError):
    pass


class SupabaseCollectionBatchRepository:
    def __init__(self, client: SupabaseRestClient, *, insert_batch_size: int = 200) -> None:
        self._client = client
        self._insert_batch_size = insert_batch_size

    def create_batch(self, result: SourceCollectionDebugResponse) -> CollectionBatch:
        existing = self._client.select(
            "premarket_collection_batches",
            params={"select": "*", "trace_id": f"eq.{result.trace_id}", "limit": "1"},
        )
        if existing:
            return CollectionBatch.model_validate(existing[0])
        rows = self._client.insert(
            "premarket_collection_batches",
            {
                "trace_id": result.trace_id,
                "trading_date": result.trading_date,
                "window_start": result.window.window_start,
                "window_end": result.window.window_end,
                "status": "awaiting_review",
                "source_count": len(result.sources),
                "evidence_count": len(result.evidence),
                "source_debug": [item.model_dump(mode="json") for item in result.sources],
            },
            prefer="return=representation",
        )
        batch = CollectionBatch.model_validate(_first(rows))
        unique_items = {item.hash: item for item in result.evidence}
        payload = [
            {
                "batch_id": batch.id,
                "evidence_hash": item.hash,
                "source": item.source,
                "published_at": item.published_at,
                "evidence_payload": item.model_dump(mode="json"),
            }
            for item in unique_items.values()
        ]
        for start in range(0, len(payload), self._insert_batch_size):
            self._client.insert(
                "premarket_collection_items",
                payload[start : start + self._insert_batch_size],
                prefer="return=minimal",
            )
        return batch

    def get_batch(self, batch_id: str) -> CollectionBatch:
        return CollectionBatch.model_validate(self._get_batch_row(batch_id))

    def get_batch_detail(self, batch_id: str) -> CollectionBatchDetail:
        row = self._get_batch_row(batch_id)
        return CollectionBatchDetail(
            **row,
            evidence=self.list_evidence(batch_id),
            sources=row.get("source_debug") or [],
        )

    def check_curation_schema_ready(self) -> None:
        self._client.select(
            "premarket_collection_batches",
            params={
                "select": "curated_event_count,duplicates_removed,routine_events_skipped",
                "limit": "1",
            },
        )

    def list_evidence(self, batch_id: str) -> list[Evidence]:
        rows: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        while True:
            page = self._client.select(
                "premarket_collection_items",
                params={
                    "select": "evidence_payload",
                    "batch_id": f"eq.{batch_id}",
                    "order": "created_at.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            ) or []
            rows.extend(page)
            if len(page) < page_size:
                break
            offset += page_size
        return [Evidence.model_validate(row["evidence_payload"]) for row in rows]

    def claim_batch(self, batch_id: str) -> CollectionBatch:
        rows = self._client.patch(
            "premarket_collection_batches",
            params={"id": f"eq.{batch_id}", "status": "in.(awaiting_review,failed)"},
            payload={
                "status": "ingesting",
                "approved_at": datetime.now(timezone.utc).isoformat(),
                "error": None,
            },
            prefer="return=representation",
        )
        if not rows:
            current = self.get_batch(batch_id)
            raise CollectionBatchConflictError(f"Collection batch is already {current.status}")
        return CollectionBatch.model_validate(_first(rows))

    def complete_batch(
        self,
        batch_id: str,
        summary: RAGIngestionSummary,
        *,
        curated_event_count: int,
        duplicates_removed: int,
        routine_events_skipped: int,
    ) -> CollectionBatch:
        return self._update_result(
            batch_id,
            "completed",
            summary,
            None,
            curated_event_count=curated_event_count,
            duplicates_removed=duplicates_removed,
            routine_events_skipped=routine_events_skipped,
        )

    def fail_batch(
        self,
        batch_id: str,
        error: str,
        summary: RAGIngestionSummary | None = None,
        *,
        curated_event_count: int = 0,
        duplicates_removed: int = 0,
        routine_events_skipped: int = 0,
    ) -> CollectionBatch:
        return self._update_result(
            batch_id,
            "failed",
            summary,
            error,
            curated_event_count=curated_event_count,
            duplicates_removed=duplicates_removed,
            routine_events_skipped=routine_events_skipped,
        )

    def _update_result(
        self,
        batch_id: str,
        status: str,
        summary: RAGIngestionSummary | None,
        error: str | None,
        *,
        curated_event_count: int,
        duplicates_removed: int,
        routine_events_skipped: int,
    ) -> CollectionBatch:
        summary = summary or RAGIngestionSummary(trace_id="unknown", status="failed", error=error)
        rows = self._client.patch(
            "premarket_collection_batches",
            params={"id": f"eq.{batch_id}"},
            payload={
                "status": status,
                "documents_created": summary.documents_created,
                "documents_skipped": summary.documents_skipped,
                "chunks_created": summary.chunks_created,
                "embeddings_created": summary.embeddings_created,
                "curated_event_count": curated_event_count,
                "duplicates_removed": duplicates_removed,
                "routine_events_skipped": routine_events_skipped,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "error": error,
            },
            prefer="return=representation",
        )
        return CollectionBatch.model_validate(_first(rows))

    def _get_batch_row(self, batch_id: str) -> dict[str, Any]:
        rows = self._client.select(
            "premarket_collection_batches",
            params={"select": "*", "id": f"eq.{batch_id}", "limit": "1"},
        )
        if not rows:
            raise SupabaseRestError(status_code=404, message="Collection batch not found")
        return rows[0]
