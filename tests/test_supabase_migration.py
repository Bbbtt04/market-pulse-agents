from pathlib import Path


def test_supabase_user_portal_migration_enables_rls_and_authenticated_policies():
    sql = Path("supabase/migrations/202607050001_premarket_user_portal.sql").read_text(encoding="utf-8").lower()

    tables = [
        "premarket_watchlist",
        "premarket_runs",
        "premarket_briefs",
        "premarket_source_statuses",
        "premarket_notification_settings",
    ]
    for table in tables:
        assert f"alter table public.{table} enable row level security;" in sql
        assert f"grant select, insert, update, delete on public.{table} to authenticated;" in sql

    assert "to authenticated" in sql
    assert "auth.uid()" in sql
    assert "auth.role()" not in sql


def test_rag_migration_creates_vector_tables_rpc_and_rls():
    sql = Path("supabase/migrations/202607120001_rag_knowledge_base.sql").read_text(encoding="utf-8").lower()

    for table in ["rag_knowledge_bases", "rag_documents", "rag_chunks", "rag_ingestion_runs", "rag_retrieval_runs"]:
        assert f"create table if not exists public.{table}" in sql
        assert f"alter table public.{table} enable row level security" in sql
        assert f"grant select, insert, update, delete on public.{table} to authenticated" in sql

    assert "create extension if not exists vector" in sql
    assert "embedding extensions.vector(384)" in sql
    assert "create or replace function public.match_rag_chunks" in sql
    assert "auth.role()" not in sql
