from pathlib import Path


def test_reviewed_collection_migration_defines_owned_batch_staging_tables():
    path = Path("supabase/migrations/202607120003_reviewed_collection_batches.sql")
    sql = path.read_text(encoding="utf-8").lower()

    assert "create table if not exists public.premarket_collection_batches" in sql
    assert "create table if not exists public.premarket_collection_items" in sql
    assert "awaiting_review" in sql
    assert "ingesting" in sql
    assert "completed" in sql
    assert "failed" in sql
    assert "unique (user_id, trace_id)" in sql
    assert "unique (batch_id, evidence_hash)" in sql
    assert sql.count("enable row level security") >= 2
    assert "auth.uid()" in sql
    assert "security definer" not in sql
