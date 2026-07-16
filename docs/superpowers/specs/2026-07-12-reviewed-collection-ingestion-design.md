# Reviewed Collection Ingestion Design

## Goal

Separate market-wide collection from RAG ingestion. A completed crawl is persisted as a reviewable Supabase batch, but it does not enter the knowledge base and does not run embedding or LLM inference until the authenticated user approves the whole batch.

## User Flow

1. The user starts full premarket collection from `#/crawler-debug`.
2. The backend collects every configured channel for the selected premarket window.
3. The backend stores one collection batch and its normalized evidence items in Supabase with status `awaiting_review`.
4. The page displays the complete collection result and an enabled `写入知识库` command.
5. The user reviews the sources and clicks the command once.
6. The backend atomically claims the batch by changing its status to `ingesting`.
7. The existing RAG service deduplicates documents by checksum, chunks new documents, generates Qwen3 embeddings, and writes them to the user's knowledge base.
8. The batch becomes `completed` and stores created, skipped, chunk, embedding, and error counts. The page refreshes the batch status and links to the knowledge-base view.

Collection alone never invokes the embedding model, reranker, or briefing LLM.

## Supabase Schema

### `premarket_collection_batches`

- `id uuid primary key`
- `user_id uuid not null`
- `trace_id text not null`
- `trading_date date not null`
- `window_start/window_end timestamptz not null`
- `status text`: `awaiting_review`, `ingesting`, `completed`, `failed`
- `source_count`, `evidence_count`, `documents_created`, `documents_skipped`, `chunks_created`, `embeddings_created`
- `approved_at`, `completed_at`, `error`, timestamps
- unique `(user_id, trace_id)`

### `premarket_collection_items`

- `id uuid primary key`
- `user_id uuid not null`
- `batch_id uuid not null`
- Complete normalized Evidence fields required by RAG ingestion: evidence ID/hash, source/type, title, text, URL, author, publication/fetch timestamps, stock codes, boards, query, scores, and metadata
- unique `(batch_id, evidence_hash)`

Both tables use RLS ownership policies based on `auth.uid()`. The frontend never supplies another user's batch owner.

## API

- Existing `POST /api/debug/source-collection/all`
  - Performs collection, persists the review batch, and returns the existing debug payload plus `batch_id`, `batch_status`, and `knowledge_ingestion` summary when available.
- `GET /api/debug/source-collection/batches/{batch_id}`
  - Restores batch status and review data after refresh.
- `POST /api/debug/source-collection/batches/{batch_id}/ingest`
  - Claims and ingests the whole batch. It accepts no evidence payload from the browser.
  - Repeated calls after completion return the stored result and do not duplicate RAG documents.

## Concurrency And Failure Handling

- Approval uses a conditional update from `awaiting_review` or `failed` to `ingesting`; only one request can claim the batch.
- A request against an `ingesting` batch returns a conflict response instead of starting duplicate GPU work.
- RAG checksum uniqueness remains the final deduplication boundary across different collection batches.
- A failed ingestion stores the error and partial counters, changes the batch to `failed`, and allows an explicit retry.
- Source collection success is retained even when later ingestion fails.

## Frontend

- The collection result summary shows `待审核`, `写入中`, `已入库`, or `入库失败`.
- `写入知识库` appears only when a batch is reviewable and is disabled while ingesting.
- A confirmation dialog states the evidence count and clarifies that the whole batch will be written.
- During ingestion, the page shows a loading state specific to chunking and Qwen3 embedding.
- Completion displays created/skipped/chunk counts and a command to open `#/knowledge`.

## Scheduled Operation

The scheduler will call the same collection operation. A future policy setting can either leave scheduled batches in `awaiting_review` or call the same ingest service automatically. No separate scheduled ingestion implementation is introduced in this feature.

## Verification

- Repository tests cover batch persistence, evidence reconstruction, RLS-oriented ownership fields, idempotent completion, and failed retry.
- API tests cover authentication, collection response fields, claim conflicts, and repeated approval.
- Service tests prove collection alone does not call embeddings and approval ingests the complete batch.
- Frontend build and local browser checks cover all status and loading states.
- Full Python test suite and production frontend build must pass before restart.
