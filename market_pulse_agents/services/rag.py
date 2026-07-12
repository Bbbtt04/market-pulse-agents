from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from datetime import datetime, timezone

from market_pulse_agents.repositories.rag import SupabaseRAGRepository
from market_pulse_agents.schemas.evidence import Evidence, SourceType
from market_pulse_agents.schemas.rag import (
    RAGChunkMatch,
    RAGIngestionSummary,
    RAGSearchResponse,
)
from market_pulse_agents.services.embeddings import EmbeddingProvider
from market_pulse_agents.services.rag_trace import RAGTraceStore, default_rag_trace_store


class RAGService:
    def __init__(
        self,
        repository: SupabaseRAGRepository,
        embeddings: EmbeddingProvider,
        *,
        trace_store: RAGTraceStore | None = None,
        top_k: int = 8,
        similarity_threshold: float = 0.12,
    ) -> None:
        self.repository = repository
        self.embeddings = embeddings
        self.trace_store = trace_store or default_rag_trace_store
        self.top_k = top_k
        self.similarity_threshold = similarity_threshold

    def ingest_evidence(self, evidence: Sequence[Evidence], trace_id: str, stock_code: str | None = None) -> RAGIngestionSummary:
        summary = RAGIngestionSummary(trace_id=trace_id, documents_seen=len(evidence))
        try:
            knowledge_base = self.repository.ensure_default_knowledge_base(
                model=self.embeddings.model,
                dimensions=self.embeddings.dimensions,
            )
            summary.knowledge_base_id = knowledge_base.id
            for item in evidence:
                if not item.title.strip() and not item.text.strip():
                    summary.documents_skipped += 1
                    continue
                document, created = self.repository.upsert_document(knowledge_base.id, item)
                if not created:
                    summary.documents_skipped += 1
                    continue
                summary.documents_created += 1
                chunks = chunk_document(item.title, item.text, item.raw_meta or {})
                vectors = self.embeddings.embed_documents([chunk["content"] for chunk in chunks])
                chunk_count = self.repository.add_chunks(knowledge_base.id, document, chunks, vectors)
                self.repository.update_knowledge_base_stats(knowledge_base.id, document_delta=1, chunk_delta=chunk_count)
                summary.chunks_created += chunk_count
                summary.embeddings_created += len(vectors)
                self.repository.record_ingestion(
                    {
                        "knowledge_base_id": knowledge_base.id,
                        "document_id": document.id,
                        "trace_id": trace_id,
                        "stock_code": stock_code,
                        "status": "completed",
                        "fetched_count": 1,
                        "chunk_count": len(chunks),
                        "embedded_count": len(vectors),
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
            return summary
        except Exception as exc:  # noqa: BLE001 - trace the failed RAG stage and let the brief continue
            summary.status = "degraded"
            summary.error = str(exc)
            return summary

    def search(
        self,
        query: str,
        trace_id: str,
        *,
        stock_code: str | None = None,
        knowledge_base_id: str | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
    ) -> RAGSearchResponse:
        limit = top_k or self.top_k
        threshold = self.similarity_threshold if similarity_threshold is None else similarity_threshold
        vector = self.embeddings.embed_query(query)
        matches = self.repository.match_chunks(
            vector,
            threshold=threshold,
            limit=limit,
            stock_code=stock_code,
            knowledge_base_id=knowledge_base_id,
            published_after=published_after,
            published_before=published_before,
        )
        self.repository.record_retrieval(
            {
                "trace_id": trace_id,
                "knowledge_base_id": knowledge_base_id,
                "query": query,
                "stock_code": stock_code,
                "top_k": limit,
                "match_count": len(matches),
                "match_ids": [item.id for item in matches],
            }
        )
        return RAGSearchResponse(query=query, stock_code=stock_code, trace_id=trace_id, matches=matches)

    @staticmethod
    def match_to_evidence(match: RAGChunkMatch, query: str) -> Evidence:
        source_type = _source_type(match.source_type)
        return Evidence(
            id=f"rag_{match.id}",
            hash=hashlib.sha256(match.content.encode("utf-8")).hexdigest(),
            source=match.source,
            source_type=source_type,
            title=match.title,
            text=match.content,
            url=match.url,
            published_at=match.published_at,
            stock_codes=match.stock_codes,
            query=query,
            credibility_score=0.72,
            relevance_score=max(0.0, min(1.0, match.similarity)),
            raw_meta={"rag": True, "chunk_id": match.id, "document_id": match.document_id, **match.metadata},
        )


def chunk_document(title: str, text: str, metadata: dict, max_chars: int = 900, overlap: int = 120) -> list[dict]:
    normalized = re.sub(r"\r\n?", "\n", text or "").strip()
    paragraphs = [item.strip() for item in re.split(r"\n\s*\n", normalized) if item.strip()]
    if not paragraphs and title.strip():
        paragraphs = [title.strip()]
    chunks: list[dict] = []
    buffer = ""
    for paragraph in paragraphs:
        if len(paragraph) <= max_chars and len(buffer) + len(paragraph) + 1 <= max_chars:
            buffer = f"{buffer}\n{paragraph}".strip()
            continue
        if buffer:
            chunks.append(buffer)
            buffer = buffer[-overlap:]
        while len(paragraph) > max_chars:
            chunks.append(paragraph[:max_chars])
            paragraph = paragraph[max_chars - overlap :]
        buffer = f"{buffer}\n{paragraph}".strip()
    if buffer:
        chunks.append(buffer)
    return [
        {
            "chunk_index": index,
            "content": f"{title}\n{content}".strip(),
            "token_count": len(content),
            "metadata": metadata,
        }
        for index, content in enumerate(chunks)
    ]


def _source_type(value: str) -> SourceType:
    try:
        return SourceType(value)
    except ValueError:
        return SourceType.WEBPAGE
