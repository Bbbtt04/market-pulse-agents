from datetime import datetime, timezone

from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.services.embeddings import LocalHashEmbeddingProvider
from market_pulse_agents.services.rag import chunk_document
from market_pulse_agents.services.rag import RAGService
from market_pulse_agents.schemas.rag import RAGChunkMatch
from market_pulse_agents.services.rag_trace import RAGTraceStore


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


def test_curated_short_event_uses_one_vector_chunk():
    chunks = chunk_document(
        "算力行业新增订单",
        "事件标题：算力行业新增订单\n事实内容：" + "新增订单信息。" * 180,
        {"curated_event": True, "canonical_source_type": "news"},
    )

    assert len(chunks) == 1
    assert chunks[0]["content"].startswith("算力行业新增订单\n")


def test_curated_announcement_splits_meaningful_sections_and_removes_boilerplate():
    text = """事件标题：利通电子许可协议公告
重要内容提示：公司控股孙公司拟签订许可协议。

一、交易概述
本次交易涉及许可使用权和关联交易审议程序。

二、对公司的影响
协议有利于相关业务开展，实际影响以履约情况为准。

三、风险提示
协议执行存在不确定性。
"""
    chunks = chunk_document(
        "利通电子许可协议公告",
        text,
        {"curated_event": True, "canonical_source_type": "announcement"},
    )

    assert len(chunks) >= 3
    assert any("交易概述" in item["content"] for item in chunks)
    assert any("风险提示" in item["content"] for item in chunks)


def test_retrieval_audit_write_failure_does_not_fail_search():
    class Repository:
        def match_chunks(self, *args, **kwargs):
            return [RAGChunkMatch(id="chunk-1", document_id="doc-1", knowledge_base_id="kb-1", title="公告", content="正文", source="巨潮", source_type="announcement", similarity=0.9)]

        def match_lexical_chunks(self, *args, **kwargs):
            return []

        def record_retrieval(self, payload):
            raise RuntimeError("proxy unavailable")

    trace_store = RAGTraceStore()
    trace_store.start("trace-1")
    service = RAGService(Repository(), LocalHashEmbeddingProvider(dimensions=64), trace_store=trace_store)

    result = service.search("公告", "trace-1")

    assert result.matches[0].id == "chunk-1"
    assert trace_store.get("trace-1").steps[-1].name == "persist_retrieval_audit"
