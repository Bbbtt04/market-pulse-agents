from datetime import datetime, timezone

from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.services.embeddings import LocalHashEmbeddingProvider
from market_pulse_agents.services.rag import chunk_document


def test_local_hash_embedding_is_deterministic_and_normalized():
    provider = LocalHashEmbeddingProvider(dimensions=64)

    first = provider.embed_query("利通电子 关联交易 公告")
    second = provider.embed_query("利通电子 关联交易 公告")

    assert first == second
    assert len(first) == 64
    assert round(sum(value * value for value in first), 6) == 1.0


def test_chunk_document_preserves_title_and_adds_overlap_for_long_text():
    chunks = chunk_document("公告标题", "甲" * 1100, {"page": 1}, max_chars=300, overlap=40)

    assert len(chunks) >= 4
    assert chunks[0]["content"].startswith("公告标题\n")
    assert chunks[1]["content"]
    assert chunks[0]["metadata"] == {"page": 1}


def test_evidence_shape_can_carry_rag_trace_metadata():
    evidence = Evidence(
        id="rag_chunk_1",
        hash="hash-1",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        title="关联交易公告",
        text="公告正文",
        published_at=datetime(2026, 7, 6, tzinfo=timezone.utc),
        raw_meta={"rag": True, "chunk_id": "chunk-1"},
    )

    assert evidence.raw_meta["rag"] is True
    assert evidence.raw_meta["chunk_id"] == "chunk-1"
