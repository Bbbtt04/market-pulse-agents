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
from market_pulse_agents.services.rerankers import Reranker
from market_pulse_agents.services.rag_trace import RAGTraceStore, default_rag_trace_store


class RAGService:
    def __init__(
        self,
        repository: SupabaseRAGRepository,
        embeddings: EmbeddingProvider,
        *,
        reranker: Reranker | None = None,
        trace_store: RAGTraceStore | None = None,
        top_k: int = 8,
        candidate_k: int = 40,
        similarity_threshold: float = 0.12,
    ) -> None:
        self.repository = repository
        self.embeddings = embeddings
        self.reranker = reranker
        self.trace_store = trace_store or default_rag_trace_store
        self.top_k = top_k
        self.candidate_k = max(candidate_k, top_k)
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
        restrict_stock_code: bool = True,
        knowledge_base_id: str | None = None,
        top_k: int | None = None,
        similarity_threshold: float | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
    ) -> RAGSearchResponse:
        limit = top_k or self.top_k
        threshold = self.similarity_threshold if similarity_threshold is None else similarity_threshold
        vector = self.embeddings.embed_query(query)
        candidate_limit = max(limit, self.candidate_k)
        filter_stock_code = stock_code if restrict_stock_code else None
        dense_matches = self.repository.match_chunks(
            vector,
            threshold=threshold,
            limit=candidate_limit,
            stock_code=filter_stock_code,
            knowledge_base_id=knowledge_base_id,
            published_after=published_after,
            published_before=published_before,
        )
        lexical_matches = self.repository.match_lexical_chunks(
            query,
            limit=candidate_limit,
            stock_code=filter_stock_code,
            knowledge_base_id=knowledge_base_id,
            published_after=published_after,
            published_before=published_before,
        )
        candidates = reciprocal_rank_fusion(dense_matches, lexical_matches)
        if self.reranker is not None and candidates:
            scores = self.reranker.score(query, [f"{item.title}\n{item.content}" for item in candidates])
            candidates = [
                item.model_copy(update={"rerank_score": score, "similarity": score})
                for item, score in zip(candidates, scores, strict=True)
            ]
            candidates.sort(key=lambda item: item.rerank_score or 0.0, reverse=True)
        matches = candidates[:limit]
        try:
            self.repository.record_retrieval(
                {
                    "trace_id": trace_id,
                    "knowledge_base_id": knowledge_base_id,
                    "query": query,
                    "stock_code": stock_code,
                    "top_k": limit,
                    "match_count": len(matches),
                    "match_ids": [item.id for item in matches],
                    "dense_match_count": len(dense_matches),
                    "lexical_match_count": len(lexical_matches),
                    "reranker_model": getattr(self.reranker, "model", None),
                }
            )
        except Exception as exc:  # noqa: BLE001 - observability must not break a completed retrieval
            self.trace_store.record(
                trace_id,
                "persist_retrieval_audit",
                "failed",
                output_summary={"reason": "retrieval audit write failed; response continues"},
                error=str(exc),
            )
        return RAGSearchResponse(query=query, stock_code=stock_code, trace_id=trace_id, matches=matches)

    def reindex_knowledge_base(
        self,
        knowledge_base_id: str,
        trace_id: str,
        *,
        limit: int = 500,
    ) -> RAGIngestionSummary:
        documents = self.repository.list_documents(knowledge_base_id, limit=limit)
        summary = RAGIngestionSummary(
            trace_id=trace_id,
            knowledge_base_id=knowledge_base_id,
            documents_seen=len(documents),
        )
        try:
            for document in documents:
                chunks = chunk_document(document.title, document.raw_text, document.metadata)
                vectors = self.embeddings.embed_documents([chunk["content"] for chunk in chunks])
                count = self.repository.replace_document_chunks(
                    knowledge_base_id, document, chunks, vectors
                )
                summary.chunks_created += count
                summary.embeddings_created += len(vectors)
                self.repository.record_ingestion(
                    {
                        "knowledge_base_id": knowledge_base_id,
                        "document_id": document.id,
                        "trace_id": trace_id,
                        "status": "completed",
                        "fetched_count": 0,
                        "chunk_count": count,
                        "embedded_count": len(vectors),
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
            self.repository.set_knowledge_base_stats(
                knowledge_base_id,
                document_count=len(documents),
                chunk_count=summary.chunks_created,
                model=self.embeddings.model,
                dimensions=self.embeddings.dimensions,
            )
            return summary
        except Exception as exc:  # noqa: BLE001 - return an inspectable rebuild result
            summary.status = "degraded"
            summary.error = str(exc)
            return summary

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
    if metadata.get("curated_event"):
        source_type = str(metadata.get("canonical_source_type") or "")
        if source_type not in {"announcement", "pdf"}:
            return [_chunk_payload(0, title, normalized or title, metadata)] if title.strip() or normalized else []
        sections = _announcement_sections(normalized)
        chunks: list[str] = []
        for section in sections:
            chunks.extend(_split_with_overlap(section, max_chars=1400, overlap=160))
        return [_chunk_payload(index, title, content, metadata) for index, content in enumerate(chunks)]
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
    return [_chunk_payload(index, title, content, metadata) for index, content in enumerate(chunks)]


def _chunk_payload(index: int, title: str, content: str, metadata: dict) -> dict:
    return {
        "chunk_index": index,
        "content": f"{title}\n{content}".strip(),
        "token_count": len(content),
        "metadata": metadata,
    }


def _announcement_sections(text: str) -> list[str]:
    if not text.strip():
        return []
    heading = re.compile(
        r"(?m)(?=^(?:重要内容提示|[一二三四五六七八九十]+[、.]|风险提示|对(?:公司|上市公司)的影响))"
    )
    parts = [part.strip() for part in heading.split(text) if part.strip()]
    if len(parts) > 1 and parts[0].startswith("事件标题：") and "\n" not in parts[0]:
        parts[1] = f"{parts[0]}\n{parts[1]}"
        parts = parts[1:]
    return parts


def _split_with_overlap(text: str, *, max_chars: int, overlap: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + max_chars])
        if start + max_chars >= len(text):
            break
        start += max_chars - overlap
    return chunks


def reciprocal_rank_fusion(
    dense_matches: Sequence[RAGChunkMatch],
    lexical_matches: Sequence[RAGChunkMatch],
    *,
    rank_constant: int = 60,
) -> list[RAGChunkMatch]:
    """Fuse independent rankings without requiring their score scales to match."""
    by_id: dict[str, RAGChunkMatch] = {}
    scores: dict[str, float] = {}
    dense_scores = {item.id: item.similarity for item in dense_matches}
    lexical_scores = {item.id: item.similarity for item in lexical_matches}
    for ranking in (dense_matches, lexical_matches):
        for rank, item in enumerate(ranking, start=1):
            by_id.setdefault(item.id, item)
            scores[item.id] = scores.get(item.id, 0.0) + 1.0 / (rank_constant + rank)
    fused = [
        item.model_copy(
            update={
                "dense_score": dense_scores.get(item.id),
                "lexical_score": lexical_scores.get(item.id),
                "rrf_score": scores[item.id],
                "similarity": max(dense_scores.get(item.id, 0.0), lexical_scores.get(item.id, 0.0)),
            }
        )
        for item in by_id.values()
    ]
    fused.sort(key=lambda item: item.rrf_score or 0.0, reverse=True)
    return fused


def _source_type(value: str) -> SourceType:
    try:
        return SourceType(value)
    except ValueError:
        return SourceType.WEBPAGE
