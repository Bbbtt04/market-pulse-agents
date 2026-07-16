from datetime import datetime, timezone

from market_pulse_agents.schemas.rag import RAGChunkMatch
from market_pulse_agents.config.settings import Settings
from market_pulse_agents.services.embeddings import Qwen3EmbeddingProvider, create_embedding_provider
from market_pulse_agents.services.rag import RAGService, reciprocal_rank_fusion
from market_pulse_agents.services.rerankers import Qwen3Reranker, create_reranker
from market_pulse_agents.repositories.rag import SupabaseRAGRepository


def _match(chunk_id: str, similarity: float) -> RAGChunkMatch:
    return RAGChunkMatch(
        id=chunk_id,
        document_id=f"doc-{chunk_id}",
        knowledge_base_id="kb-1",
        title=f"title-{chunk_id}",
        content=f"content-{chunk_id}",
        source="test",
        source_type="webpage",
        similarity=similarity,
        published_at=datetime(2026, 7, 12, tzinfo=timezone.utc),
    )


class FakeSentenceTransformer:
    def __init__(self) -> None:
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.append((list(texts), kwargs))
        return [[1.0, 0.0, 0.0] for _ in texts]


def test_qwen_embedding_is_lazy_and_uses_query_instruction_only():
    created = []
    backend = FakeSentenceTransformer()
    provider = Qwen3EmbeddingProvider(
        model="Qwen/Qwen3-Embedding-0.6B",
        dimensions=3,
        model_factory=lambda: created.append(True) or backend,
    )

    assert created == []
    assert provider.embed_documents(["利通电子公告"]) == [[1.0, 0.0, 0.0]]
    assert provider.embed_query("603629 利通电子") == [1.0, 0.0, 0.0]
    assert created == [True]
    assert backend.calls[0][0] == ["利通电子公告"]
    assert backend.calls[1][0][0].startswith("Instruct:")
    assert "603629 利通电子" in backend.calls[1][0][0]


def test_qwen_reranker_is_lazy_and_returns_backend_scores():
    created = []

    class Backend:
        def score(self, query, documents):
            assert query == "利通电子"
            assert documents == ["公告一", "公告二"]
            return [0.2, 0.9]

    reranker = Qwen3Reranker(model="Qwen/Qwen3-Reranker-0.6B", backend_factory=lambda: created.append(True) or Backend())

    assert created == []
    assert reranker.score("利通电子", ["公告一", "公告二"]) == [0.2, 0.9]
    assert created == [True]


def test_model_providers_are_reused_across_api_requests():
    settings = Settings()

    assert create_embedding_provider(settings) is create_embedding_provider(settings)
    assert create_reranker(settings) is create_reranker(settings)


def test_reciprocal_rank_fusion_merges_dense_and_lexical_candidates():
    dense = [_match("a", 0.91), _match("b", 0.80)]
    lexical = [_match("b", 0.95), _match("c", 0.70)]

    fused = reciprocal_rank_fusion(dense, lexical, rank_constant=60)

    assert [item.id for item in fused] == ["b", "a", "c"]
    assert fused[0].dense_score == 0.80
    assert fused[0].lexical_score == 0.95
    assert fused[0].rrf_score > fused[1].rrf_score


def test_rag_search_uses_hybrid_candidates_then_reranks():
    class Embeddings:
        model = "test-embedding"
        dimensions = 3

        def embed_query(self, text):
            return [1.0, 0.0, 0.0]

    class Repository:
        def match_chunks(self, *args, **kwargs):
            assert kwargs["limit"] == 20
            return [_match("a", 0.9), _match("b", 0.8)]

        def match_lexical_chunks(self, query, **kwargs):
            assert query == "603629 利通电子"
            assert kwargs["limit"] == 20
            return [_match("b", 0.95), _match("c", 0.7)]

        def record_retrieval(self, payload):
            self.payload = payload

    class Reranker:
        model = "test-reranker"

        def score(self, query, documents):
            assert len(documents) == 3
            return [0.1, 0.95, 0.5]

    repository = Repository()
    service = RAGService(repository, Embeddings(), reranker=Reranker(), top_k=2, candidate_k=20)

    response = service.search("603629 利通电子", "trace-1")

    assert [item.id for item in response.matches] == ["a", "c"]
    assert response.matches[0].rerank_score == 0.95
    assert response.matches[0].similarity == 0.95
    assert repository.payload["dense_match_count"] == 2
    assert repository.payload["lexical_match_count"] == 2


def test_rag_search_can_keep_stock_context_without_hard_stock_filter():
    class Embeddings:
        model = "test"
        dimensions = 3

        def embed_query(self, text):
            return [1.0, 0.0, 0.0]

    class Repository:
        def match_chunks(self, *args, **kwargs):
            self.dense_stock_code = kwargs["stock_code"]
            return []

        def match_lexical_chunks(self, *args, **kwargs):
            self.lexical_stock_code = kwargs["stock_code"]
            return []

        def record_retrieval(self, payload):
            pass

    repository = Repository()
    response = RAGService(repository, Embeddings()).search(
        "603629 利通电子 AI算力",
        "trace-all-market",
        stock_code="603629",
        restrict_stock_code=False,
    )

    assert response.stock_code == "603629"
    assert repository.dense_stock_code is None
    assert repository.lexical_stock_code is None


def test_pending_existing_document_is_reembedded_on_next_ingestion():
    row = {
        "id": "doc-1",
        "knowledge_base_id": "kb-1",
        "source": "巨潮资讯",
        "source_type": "announcement",
        "title": "利通电子公告",
        "raw_text": "公告全文",
        "checksum": "hash-1",
        "status": "pending",
        "chunk_count": 0,
    }

    class Client:
        def select(self, table, params):
            return [row]

        def patch(self, table, params, payload, prefer):
            self.patch_payload = payload
            return None

        def delete(self, table, params):
            self.deleted = (table, params)

    from market_pulse_agents.schemas.evidence import Evidence, SourceType

    client = Client()
    repository = SupabaseRAGRepository(client)
    evidence = Evidence(
        id="ev-1",
        hash="hash-1",
        source="巨潮资讯",
        source_type=SourceType.ANNOUNCEMENT,
        title="利通电子公告",
        text="公告全文",
    )

    document, should_embed = repository.upsert_document("kb-1", evidence)

    assert should_embed is True
    assert document.status == "processing"
    assert client.patch_payload == {"status": "processing"}
    assert client.deleted == ("rag_chunks", {"document_id": "eq.doc-1"})


def test_reindex_rebuilds_chunks_from_persisted_raw_documents():
    from market_pulse_agents.schemas.rag import RAGDocument

    document = RAGDocument(
        id="doc-1",
        knowledge_base_id="kb-1",
        source="巨潮资讯",
        source_type="announcement",
        title="利通电子公告",
        raw_text="这是已持久化的公告全文。",
        checksum="hash-1",
        status="pending",
    )

    class Embeddings:
        model = "test-embedding"
        dimensions = 3

        def embed_documents(self, texts):
            self.texts = texts
            return [[1.0, 0.0, 0.0] for _ in texts]

    class Repository:
        def list_documents(self, knowledge_base_id, limit=500):
            return [document]

        def replace_document_chunks(self, knowledge_base_id, item, chunks, vectors):
            self.replaced = (knowledge_base_id, item.id, chunks, vectors)
            return len(chunks)

        def set_knowledge_base_stats(self, knowledge_base_id, document_count, chunk_count, model, dimensions):
            self.stats = (knowledge_base_id, document_count, chunk_count, model, dimensions)

        def record_ingestion(self, payload):
            self.ingestion = payload

    repository = Repository()
    embeddings = Embeddings()
    service = RAGService(repository, embeddings)

    summary = service.reindex_knowledge_base("kb-1", "trace-reindex")

    assert summary.status == "completed"
    assert summary.documents_seen == 1
    assert summary.chunks_created == 1
    assert embeddings.texts[0].startswith("利通电子公告\n")
    assert repository.stats == ("kb-1", 1, 1, "test-embedding", 3)
