from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from market_pulse_agents.schemas.collection_batch import CollectionBatch
from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.schemas.job import PremarketWindow
from market_pulse_agents.schemas.rag import RAGIngestionSummary
from market_pulse_agents.schemas.source_debug import SourceCollectionDebugResponse
from market_pulse_agents.services.collection_review import CollectionBatchConflictError, ReviewedCollectionService


def _batch(status="awaiting_review"):
    return CollectionBatch(
        id="batch-1",
        trace_id="trace-1",
        trading_date=date(2026, 7, 13),
        window_start=datetime(2026, 7, 10, 15, tzinfo=timezone.utc),
        window_end=datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc),
        status=status,
        source_count=2,
        evidence_count=2,
    )


def _evidence(identifier):
    return Evidence(
        id=identifier,
        hash=f"hash-{identifier}",
        source="test-source",
        source_type=SourceType.NEWS,
        title=f"title-{identifier}",
        text=f"text-{identifier}",
        published_at=datetime(2026, 7, 12, tzinfo=timezone.utc),
    )


def _collection():
    return SourceCollectionDebugResponse(
        trace_id="trace-1",
        trading_date=date(2026, 7, 13),
        window=PremarketWindow(
            trading_date=date(2026, 7, 13),
            window_start=datetime(2026, 7, 10, 15, tzinfo=timezone.utc),
            window_end=datetime(2026, 7, 13, 9, 15, tzinfo=timezone.utc),
        ),
        evidence=[_evidence("one"), _evidence("two")],
    )


def test_stage_persists_batch_without_invoking_rag():
    class Repository:
        def create_batch(self, result):
            self.result = result
            return _batch()

    class RAG:
        def ingest_evidence(self, *args, **kwargs):
            raise AssertionError("staging must not invoke RAG")

    repository = Repository()
    service = ReviewedCollectionService(
        repository,
        RAG(),
        markdown_writer=lambda _: Path(__file__).resolve().parents[1]
        / "artifacts"
        / "collection-reviews"
        / "2026-07-13_trace-1.md",
    )

    result = service.stage(_collection())

    assert repository.result.trace_id == "trace-1"
    assert result.batch_id == "batch-1"
    assert result.batch_status == "awaiting_review"
    assert result.review_markdown_path == "artifacts/collection-reviews/2026-07-13_trace-1.md"


def test_stage_writes_markdown_before_creating_supabase_batch():
    events = []

    class Repository:
        def create_batch(self, result):
            events.append("supabase")
            raise RuntimeError("Supabase unavailable")

    class RAG:
        pass

    def write_markdown(result):
        events.append("markdown")
        return Path(__file__).resolve().parents[1] / "artifacts" / "collection-reviews" / "review.md"

    with pytest.raises(RuntimeError, match="Supabase unavailable"):
        ReviewedCollectionService(Repository(), RAG(), markdown_writer=write_markdown).stage(_collection())

    assert events == ["markdown", "supabase"]


def test_ingest_claims_batch_and_sends_every_item_to_rag():
    evidence = [_evidence("one"), _evidence("two")]

    class Repository:
        def check_curation_schema_ready(self):
            self.schema_checked = True

        def get_batch(self, batch_id):
            return _batch()

        def claim_batch(self, batch_id):
            assert self.schema_checked is True
            self.claimed = batch_id
            return _batch("ingesting")

        def list_evidence(self, batch_id):
            return evidence

        def complete_batch(self, batch_id, summary, **metrics):
            self.summary = summary
            return _batch("completed").model_copy(
                update={"documents_created": summary.documents_created, "documents_skipped": summary.documents_skipped}
            )

        def fail_batch(self, batch_id, error, summary, **metrics):
            raise AssertionError(error)

    class RAG:
        def ingest_evidence(self, items, trace_id):
            self.items = items
            self.trace_id = trace_id
            return RAGIngestionSummary(
                trace_id=trace_id,
                documents_seen=2,
                documents_created=1,
                documents_skipped=1,
                chunks_created=3,
                embeddings_created=3,
            )

    repository = Repository()
    rag = RAG()
    result = ReviewedCollectionService(repository, rag).ingest("batch-1")

    assert repository.claimed == "batch-1"
    assert len(rag.items) == 2
    assert {item.raw_meta["member_hashes"][0] for item in rag.items} == {"hash-one", "hash-two"}
    assert rag.trace_id == "trace-1"
    assert result.status == "completed"
    assert result.documents_created == 1
    assert result.documents_skipped == 1


def test_completed_batch_is_idempotent_and_ingesting_batch_conflicts():
    class Repository:
        def __init__(self, status):
            self.status = status

        def get_batch(self, batch_id):
            return _batch(self.status)

    class RAG:
        def ingest_evidence(self, *args, **kwargs):
            raise AssertionError("RAG must not run")

    completed = ReviewedCollectionService(Repository("completed"), RAG()).ingest("batch-1")
    assert completed.status == "completed"

    with pytest.raises(CollectionBatchConflictError):
        ReviewedCollectionService(Repository("ingesting"), RAG()).ingest("batch-1")


def test_ingest_curates_duplicate_articles_before_rag():
    first = _evidence("one")
    duplicate = _evidence("two").model_copy(
        update={"title": first.title, "text": first.text, "url": "https://news.test/same"}
    )

    class Repository:
        def check_curation_schema_ready(self):
            self.schema_checked = True

        def get_batch(self, batch_id):
            return _batch()

        def claim_batch(self, batch_id):
            assert self.schema_checked is True
            return _batch("ingesting")

        def list_evidence(self, batch_id):
            return [first, duplicate]

        def complete_batch(
            self,
            batch_id,
            summary,
            *,
            curated_event_count,
            duplicates_removed,
            routine_events_skipped,
        ):
            self.metrics = (curated_event_count, duplicates_removed, routine_events_skipped)
            return _batch("completed").model_copy(
                update={"curated_event_count": curated_event_count, "duplicates_removed": duplicates_removed}
            )

        def fail_batch(self, batch_id, error, summary=None, **kwargs):
            raise AssertionError(error)

    class RAG:
        def ingest_evidence(self, items, trace_id):
            self.items = items
            return RAGIngestionSummary(trace_id=trace_id, documents_seen=len(items))

    repository = Repository()
    rag = RAG()

    result = ReviewedCollectionService(repository, rag).ingest("batch-1")

    assert len(rag.items) == 1
    assert rag.items[0].raw_meta["curated_event"] is True
    assert repository.metrics == (1, 1, 0)
    assert result.curated_event_count == 1
