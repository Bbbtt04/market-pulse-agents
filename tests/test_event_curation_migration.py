from pathlib import Path


def test_event_curation_migration_adds_batch_metrics():
    sql = Path("supabase/migrations/202607130001_event_curation_metrics.sql").read_text(encoding="utf-8").lower()

    assert "curated_event_count" in sql
    assert "duplicates_removed" in sql
    assert "routine_events_skipped" in sql
    assert "alter table public.premarket_collection_batches" in sql
