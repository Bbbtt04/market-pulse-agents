from datetime import datetime, timezone

import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from market_pulse_agents.api.routes import create_router
from market_pulse_agents.schemas.rag import RAGChunk, RAGChunkMatch, RAGDocument, RAGKnowledgeBase, RAGSearchResponse


class FakeRAGRepository:
    def check_hybrid_search_ready(self):
        return True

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

    def list_document_chunks(self, document_id, limit=500):
        return [
            RAGChunk(
                id="chunk-1",
                document_id=document_id,
                knowledge_base_id="kb-1",
                chunk_index=0,
                content="公告正文第一段",
                token_count=12,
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
    chunks = client.get("/api/rag/documents/doc-1/chunks", headers={"Authorization": "Bearer test"})
    search = client.get("/api/rag/search?q=利通电子&stock_code=603629", headers={"Authorization": "Bearer test"})

    assert bases.status_code == 200
    assert bases.json()[0]["chunk_count"] == 2
    assert documents.status_code == 200
    assert documents.json()[0]["title"] == "利通电子公告"
    assert chunks.status_code == 200
    assert chunks.json()[0]["content"] == "公告正文第一段"
    assert search.status_code == 200
    assert search.json()["matches"][0]["similarity"] == 0.9


def test_rag_status_endpoint_exposes_database_and_embedding_diagnostics():
    client = create_test_client()

    response = client.get("/api/debug/rag/status", headers={"Authorization": "Bearer test"})

    assert response.status_code == 200
    body = response.json()
    assert body["database_available"] is True
    assert body["knowledge_base_count"] == 1
    assert body["embedding_dimensions"] == 1024
    assert body["reranker_model"] == "Qwen/Qwen3-Reranker-0.6B"
    assert body["candidate_k"] == 40
    assert body["hybrid_search_available"] is True


def test_agent_chat_returns_grounded_answer_and_execution_trace():
    client = create_test_client()

    response = client.post(
        "/api/agent/chat",
        headers={"Authorization": "Bearer test"},
        json={"message": "利通电子公告讲了什么", "knowledge_base_id": "kb-1", "enable_model": False},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"]
    assert body["matches"][0]["id"] == "chunk-1"
    assert body["answer_mode"] == "grounded_fallback"
    assert body["context_manifest"]["token_estimate"] <= body["context_manifest"]["token_budget"]
    assert any(item["kind"] == "evidence" for item in body["context_manifest"]["included"])

    trace = client.get(f"/api/debug/rag/traces/{body['trace_id']}", headers={"Authorization": "Bearer test"})
    assert trace.status_code == 200
    assert [step["name"] for step in trace.json()["steps"]] == [
        "intent_analysis",
        "web_search",
        "skill_router",
        "rag_retrieval",
        "rag_retrieval",
        "context_assembly",
        "answer_generation",
        "answer_generation",
        "conclusion",
    ]


def test_agent_chat_streams_real_progress_before_final_result():
    client = create_test_client()

    response = client.post(
        "/api/agent/chat/stream",
        headers={"Authorization": "Bearer test"},
        json={"message": "利通电子公告讲了什么", "knowledge_base_id": "kb-1", "enable_model": False},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]
    progress = [event for event in events if event["type"] == "progress"]

    assert [event["stage"] for event in progress] == [
        "understanding",
        "understanding",
        "web_search",
        "skill_router",
        "rag_retrieval",
        "rag_retrieval",
        "context_assembly",
        "context_assembly",
        "answer_generation",
        "answer_generation",
        "conclusion",
    ]
    assert events[-1]["type"] == "result"
    assert events[-1]["result"]["answer_mode"] == "grounded_fallback"


def test_agent_chat_streams_model_authored_evidence_summary_and_answer_deltas(monkeypatch):
    class FakeStreamingChat:
        def bind_tools(self, tools):
            assert any(tool["function"]["name"] == "search_knowledge_base" for tool in tools)
            return self

        def invoke(self, messages):
            if any(type(message).__name__ == "ToolMessage" for message in messages):
                return SimpleNamespace(tool_calls=[])
            return SimpleNamespace(
                tool_calls=[
                    {
                        "name": "search_knowledge_base",
                        "args": {"query": "利通电子公告"},
                        "id": "call-rag-1",
                    }
                ]
            )

        def stream(self, messages):
            text = (
                "<analysis_summary>公告是主要证据，未披露的信息需保留不确定性。</analysis_summary>"
                "<answer>这是基于证据生成的回答。</answer>"
            )
            for index in range(0, len(text), 9):
                yield SimpleNamespace(content=text[index:index + 9])

    monkeypatch.setattr(
        "market_pulse_agents.services.chat_agent.create_chat_llm",
        lambda settings: SimpleNamespace(_chat=FakeStreamingChat()),
    )
    client = create_test_client()

    response = client.post(
        "/api/agent/chat/stream",
        headers={"Authorization": "Bearer test"},
        json={"message": "利通电子公告讲了什么", "knowledge_base_id": "kb-1"},
    )

    events = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]
    plan = "".join(event["delta"] for event in events if event["type"] == "reasoning_delta")
    answer = "".join(event["delta"] for event in events if event["type"] == "answer_delta")
    tool_events = [event for event in events if event["type"] == "tool_call"]

    assert plan == "公告是主要证据，未披露的信息需保留不确定性。"
    assert answer == "这是基于证据生成的回答。"
    assert [(event["tool_name"], event["status"]) for event in tool_events] == [
        ("search_knowledge_base", "running"),
        ("search_knowledge_base", "completed"),
    ]
    assert events[-1]["result"]["answer"] == answer


def test_model_tool_agent_returns_evidence_insufficient_when_no_tool_is_called(monkeypatch):
    class FakeNoToolChat:
        def bind_tools(self, tools):
            return self

        def invoke(self, messages):
            return SimpleNamespace(tool_calls=[])

        def stream(self, messages):  # pragma: no cover - no evidence must skip answer generation
            raise AssertionError("answer generation must not run without evidence")

    monkeypatch.setattr(
        "market_pulse_agents.services.chat_agent.create_chat_llm",
        lambda settings: SimpleNamespace(_chat=FakeNoToolChat()),
    )
    client = create_test_client()

    response = client.post(
        "/api/agent/chat/stream",
        headers={"Authorization": "Bearer test"},
        json={"message": "利通电子公告讲了什么", "knowledge_base_id": "kb-1"},
    )

    events = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["result"]["answer_mode"] == "grounded_fallback"
    assert "没有召回" in events[-1]["result"]["answer"]
