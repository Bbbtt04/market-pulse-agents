from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.schemas.rag import RAGChunkMatch, RAGDocument, RAGKnowledgeBase, RAGSearchResponse


class FakeRAGRepository:
    def list_knowledge_bases(self):
        return [
            RAGKnowledgeBase(
                id="kb-1",
                slug="market-public",
                name="盘前公开信息库",
                embedding_model="local-char-ngram-v1",
                embedding_dimensions=384,
                document_count=1,
                chunk_count=2,
            )
        ]

    def list_documents(self, knowledge_base_id, query=None, limit=100):
        return [
            RAGDocument(
                id="doc-1",
                knowledge_base_id=knowledge_base_id,
                source="测试来源",
                source_type="announcement",
                title="利通电子公告",
                raw_text="公告正文",
                checksum="checksum-1",
                chunk_count=2,
                created_at=datetime.now(timezone.utc),
            )
        ]


class FakeRAGService:
    def __init__(self):
        self.repository = FakeRAGRepository()

    def search(self, query, trace_id, **kwargs):
        return RAGSearchResponse(
            query=query,
            trace_id=trace_id,
            matches=[
                RAGChunkMatch(
                    id="chunk-1",
                    document_id="doc-1",
                    knowledge_base_id="kb-1",
                    title="利通电子公告",
                    content="公告正文",
                    source="测试来源",
                    source_type="announcement",
                    similarity=0.9,
                )
            ],
        )


def create_test_client():
    service = FakeRAGService()
    app = FastAPI()
    app.include_router(create_router(workflow=None, rag_service_factory=lambda token: service))
    return TestClient(app)


def test_rag_endpoints_require_bearer_token():
    client = create_test_client()

    response = client.get("/api/rag/knowledge-bases")

    assert response.status_code == 401


def test_rag_knowledge_base_and_search_endpoints_return_debug_data():
    client = create_test_client()

    bases = client.get("/api/rag/knowledge-bases", headers={"Authorization": "Bearer test"})
    documents = client.get("/api/rag/knowledge-bases/kb-1/documents", headers={"Authorization": "Bearer test"})
    search = client.get("/api/rag/search?q=利通电子&stock_code=603629", headers={"Authorization": "Bearer test"})

    assert bases.status_code == 200
    assert bases.json()[0]["chunk_count"] == 2
    assert documents.status_code == 200
    assert documents.json()[0]["title"] == "利通电子公告"
    assert search.status_code == 200
    assert search.json()["matches"][0]["similarity"] == 0.9


def test_rag_status_endpoint_exposes_database_and_embedding_diagnostics():
    client = create_test_client()

    response = client.get("/api/debug/rag/status", headers={"Authorization": "Bearer test"})

    assert response.status_code == 200
    body = response.json()
    assert body["database_available"] is True
    assert body["knowledge_base_count"] == 1
    assert body["embedding_dimensions"] == 384
