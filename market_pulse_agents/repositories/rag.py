from __future__ import annotations

from datetime import datetime
from typing import Any

from market_pulse_agents.repositories.supabase import SupabaseRestClient, SupabaseRestError, _first
from market_pulse_agents.schemas.evidence import Evidence
from market_pulse_agents.schemas.rag import RAGChunk, RAGChunkMatch, RAGDocument, RAGKnowledgeBase


class SupabaseRAGRepository:
    def __init__(self, client: SupabaseRestClient) -> None:
        self._client = client

    def ensure_default_knowledge_base(self, *, model: str, dimensions: int) -> RAGKnowledgeBase:
        rows = self._client.select(
            "rag_knowledge_bases",
            params={"select": "*", "slug": "eq.market-public", "limit": "1"},
        )
        if rows:
            return RAGKnowledgeBase.model_validate(rows[0])
        rows = self._client.insert(
            "rag_knowledge_bases",
            {
                "slug": "market-public",
                "name": "盘前公开信息库",
                "description": "公告、快讯、行情和公开 PDF 的可追溯 RAG 文档库。",
                "visibility": "private",
                "embedding_model": model,
                "embedding_dimensions": dimensions,
            },
            prefer="return=representation",
        )
        return RAGKnowledgeBase.model_validate(_first(rows))

    def list_knowledge_bases(self) -> list[RAGKnowledgeBase]:
        rows = self._client.select(
            "rag_knowledge_bases",
            params={"select": "*", "order": "updated_at.desc"},
        )
        return [RAGKnowledgeBase.model_validate(row) for row in rows or []]

    def check_hybrid_search_ready(self) -> bool:
        self._client.rpc(
            "match_rag_chunks_lexical",
            {"query_text": "__rag_healthcheck__", "match_count": 1},
        )
        return True

    def list_documents(self, knowledge_base_id: str, query: str | None = None, limit: int = 100) -> list[RAGDocument]:
        rows = self._client.select(
            "rag_documents",
            params={
                "select": "*",
                "knowledge_base_id": f"eq.{knowledge_base_id}",
                "order": "created_at.desc",
                "limit": str(min(limit, 500)),
            },
        )
        documents = [RAGDocument.model_validate(row) for row in rows or []]
        keyword = (query or "").strip().lower()
        if not keyword:
            return documents
        return [
            item
            for item in documents
            if keyword in item.title.lower()
            or keyword in item.source.lower()
            or keyword in item.raw_text.lower()
            or any(keyword in code.lower() for code in item.stock_codes)
        ]

    def list_document_chunks(self, document_id: str, limit: int = 500) -> list[RAGChunk]:
        rows = self._client.select(
            "rag_chunks",
            params={
                "select": "*",
                "document_id": f"eq.{document_id}",
                "order": "chunk_index.asc",
                "limit": str(min(limit, 500)),
            },
        )
        return [RAGChunk.model_validate(row) for row in rows or []]

    def upsert_document(self, knowledge_base_id: str, evidence: Evidence) -> tuple[RAGDocument, bool]:
        rows = self._client.select(
            "rag_documents",
            params={
                "select": "*",
                "knowledge_base_id": f"eq.{knowledge_base_id}",
                "checksum": f"eq.{evidence.hash}",
                "limit": "1",
            },
        )
        if rows:
            document = RAGDocument.model_validate(rows[0])
            if document.status not in {"pending", "failed"}:
                return document, False
            self._client.delete("rag_chunks", params={"document_id": f"eq.{document.id}"})
            self._client.patch(
                "rag_documents",
                params={"id": f"eq.{document.id}"},
                payload={"status": "processing"},
                prefer="return=minimal",
            )
            return document.model_copy(update={"status": "processing"}), True
        payload = {
            "knowledge_base_id": knowledge_base_id,
            "source": evidence.source,
            "source_type": evidence.source_type.value,
            "title": evidence.title,
            "raw_text": evidence.text,
            "url": evidence.url,
            "author": evidence.author,
            # Sources without a published timestamp still need a retrievable freshness boundary.
            "published_at": _iso(evidence.published_at or evidence.fetched_at),
            "stock_codes": evidence.stock_codes,
            "boards": evidence.boards,
            "checksum": evidence.hash,
            "status": "processing",
            "metadata": evidence.raw_meta or {},
        }
        rows = self._client.insert("rag_documents", payload, prefer="return=representation")
        return RAGDocument.model_validate(_first(rows)), True

    def add_chunks(
        self,
        knowledge_base_id: str,
        document: RAGDocument,
        chunks: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> int:
        if not chunks:
            return 0
        payload = []
        for chunk, embedding in zip(chunks, embeddings, strict=True):
            payload.append(
                {
                    "knowledge_base_id": knowledge_base_id,
                    "document_id": document.id,
                    "chunk_index": chunk["chunk_index"],
                    "content": chunk["content"],
                    "token_count": chunk["token_count"],
                    "page_number": chunk.get("page_number"),
                    "embedding": embedding,
                    "metadata": chunk.get("metadata") or {},
                }
            )
        self._client.insert("rag_chunks", payload, prefer="return=minimal")
        self._client.patch(
            "rag_documents",
            params={"id": f"eq.{document.id}"},
            payload={"status": "completed", "chunk_count": len(payload)},
            prefer="return=minimal",
        )
        return len(payload)

    def replace_document_chunks(
        self,
        knowledge_base_id: str,
        document: RAGDocument,
        chunks: list[dict[str, Any]],
        embeddings: list[list[float]],
    ) -> int:
        self._client.delete("rag_chunks", params={"document_id": f"eq.{document.id}"})
        self._client.patch(
            "rag_documents",
            params={"id": f"eq.{document.id}"},
            payload={"status": "processing", "chunk_count": 0},
            prefer="return=minimal",
        )
        return self.add_chunks(knowledge_base_id, document, chunks, embeddings)

    def set_knowledge_base_stats(
        self,
        knowledge_base_id: str,
        *,
        document_count: int,
        chunk_count: int,
        model: str,
        dimensions: int,
    ) -> None:
        self._client.patch(
            "rag_knowledge_bases",
            params={"id": f"eq.{knowledge_base_id}"},
            payload={
                "embedding_model": model,
                "embedding_dimensions": dimensions,
                "document_count": document_count,
                "chunk_count": chunk_count,
                "last_ingested_at": datetime.now().astimezone().isoformat(),
            },
            prefer="return=minimal",
        )

    def update_knowledge_base_stats(self, knowledge_base_id: str, *, document_delta: int, chunk_delta: int) -> None:
        rows = self._client.select(
            "rag_knowledge_bases",
            params={"select": "document_count,chunk_count", "id": f"eq.{knowledge_base_id}", "limit": "1"},
        )
        if not rows:
            return
        current = rows[0]
        self._client.patch(
            "rag_knowledge_bases",
            params={"id": f"eq.{knowledge_base_id}"},
            payload={
                "document_count": int(current.get("document_count", 0)) + document_delta,
                "chunk_count": int(current.get("chunk_count", 0)) + chunk_delta,
                "last_ingested_at": datetime.now().astimezone().isoformat(),
            },
            prefer="return=minimal",
        )

    def record_ingestion(self, payload: dict[str, Any]) -> None:
        self._client.insert("rag_ingestion_runs", payload, prefer="return=minimal")

    def match_chunks(
        self,
        embedding: list[float],
        *,
        threshold: float,
        limit: int,
        stock_code: str | None = None,
        knowledge_base_id: str | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
    ) -> list[RAGChunkMatch]:
        rows = self._client.rpc(
            "match_rag_chunks",
            {
                "query_embedding": embedding,
                "match_threshold": threshold,
                "match_count": min(limit, 50),
                "filter_stock_code": stock_code,
                "filter_knowledge_base_id": knowledge_base_id,
                "filter_published_after": _iso(published_after),
                "filter_published_before": _iso(published_before),
            },
        )
        return [RAGChunkMatch.model_validate(row) for row in rows or []]

    def match_lexical_chunks(
        self,
        query: str,
        *,
        limit: int,
        stock_code: str | None = None,
        knowledge_base_id: str | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
    ) -> list[RAGChunkMatch]:
        rows = self._client.rpc(
            "match_rag_chunks_lexical",
            {
                "query_text": query,
                "match_count": min(limit, 50),
                "filter_stock_code": stock_code,
                "filter_knowledge_base_id": knowledge_base_id,
                "filter_published_after": _iso(published_after),
                "filter_published_before": _iso(published_before),
            },
        )
        return [RAGChunkMatch.model_validate(row) for row in rows or []]

    def record_retrieval(self, payload: dict[str, Any]) -> None:
        self._client.insert("rag_retrieval_runs", payload, prefer="return=minimal")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
