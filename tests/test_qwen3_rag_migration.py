from pathlib import Path


def test_qwen3_rag_migration_enables_1024_dimensional_hybrid_search():
    migration = Path("supabase/migrations/202607120002_qwen3_hybrid_rag.sql")
    sql = migration.read_text(encoding="utf-8").lower()

    assert "vector(1024)" in sql
    assert "using hnsw" in sql
    assert "pg_trgm" in sql
    assert "match_rag_chunks_lexical" in sql
    assert "match_rag_chunks" in sql
    assert "auth.uid()" in sql
    assert "security definer" not in sql
