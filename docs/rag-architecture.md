# RAG Architecture

## Runtime flow

1. Source collectors persist the complete evidence title, body, URL, publication time, stock codes, and metadata in `rag_documents`.
2. Paragraph-aware chunking produces overlapping chunks. `rag_documents.raw_text` remains the source of truth; chunks and vectors are reproducible indexes.
3. `Qwen/Qwen3-Embedding-0.6B` embeds documents locally into normalized 1024-dimensional vectors. Query text receives an A-share retrieval instruction; documents do not.
4. Supabase runs two recall paths in parallel:
   - pgvector HNSW cosine search for semantic similarity.
   - `pg_trgm` search plus exact stock-code scoring for names, codes, titles, and literal event terms.
5. Reciprocal rank fusion combines both rankings without assuming their score ranges are comparable.
6. `Qwen/Qwen3-Reranker-0.6B` scores the top candidate pool against the complete query and returns the final evidence list.
7. The LLM receives selected evidence with source URLs and produces the factual premarket brief. Compliance cleanup removes investment-advice phrasing before persistence and delivery.

## Persistence

- `rag_knowledge_bases`: model configuration and aggregate counts.
- `rag_documents`: durable source text and provenance.
- `rag_chunks`: reproducible chunks and 1024-dimensional vectors.
- `rag_ingestion_runs`: ingestion and rebuild diagnostics.
- `rag_retrieval_runs`: query, dense/lexical counts, final IDs, and reranker model.
- `premarket_briefs.rag_trace_id`: links a generated brief to its execution trace.

All exposed tables keep RLS enabled and are scoped by `auth.uid()`. Retrieval functions use invoker security and explicitly filter by the authenticated user.

## Local model profile

The default profile targets the installed RTX 4060 8 GB:

- Embedding batch size: 8
- Reranker batch size: 4
- Maximum sequence length: 4096
- Dense/lexical candidate pool: 40 each
- Final results: 8

Both models are lazy-loaded. API startup and crawler-only debugging do not allocate model memory or consume LLM tokens.
