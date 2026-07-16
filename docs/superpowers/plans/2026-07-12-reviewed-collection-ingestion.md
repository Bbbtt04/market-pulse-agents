# Reviewed Collection Ingestion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist each full-source crawl as a Supabase review batch and ingest the complete batch into RAG only after an authenticated user confirms it.

**Architecture:** A user-scoped staging repository stores one batch row plus normalized Evidence JSON rows. The crawler-debug service stages successful results without loading Qwen models. A separate approval service conditionally claims a batch, reconstructs Evidence objects, invokes the existing `RAGService.ingest_evidence`, and persists completion counters. The React page exposes the batch status and one whole-batch approval command.

**Tech Stack:** Python 3.13, FastAPI, Pydantic 2, Supabase PostgREST/Postgres RLS, React 18, Vite, pytest.

## Global Constraints

- Collection alone must not call embeddings, reranker, or an LLM.
- Approval ingests every item in the selected batch; there is no per-item selection.
- Browser requests send only `batch_id`, never thousands of evidence rows.
- Batch claiming must prevent concurrent duplicate GPU work.
- Existing RAG checksum deduplication remains authoritative across batches.
- Do not commit changes unless the user explicitly requests a commit.

---

### Task 1: Supabase Batch Schema And Models

**Files:**
- Create: `supabase/migrations/202607120003_reviewed_collection_batches.sql`
- Create: `market_pulse_agents/schemas/collection_batch.py`
- Modify: `market_pulse_agents/schemas/source_debug.py`
- Test: `tests/test_collection_batch_migration.py`

**Interfaces:**
- Produces `CollectionBatchStatus`, `CollectionBatch`, and `CollectionBatchDetail`.
- Extends `SourceCollectionDebugResponse` with `batch_id`, `batch_status`, and `knowledge_ingestion`.

- [ ] Write a failing migration test requiring two RLS-enabled tables, ownership policies, the four-state check constraint, unique `(user_id, trace_id)`, and unique `(batch_id, evidence_hash)`.
- [ ] Run `python -m pytest tests/test_collection_batch_migration.py -q` and confirm the migration file is missing.
- [ ] Add the migration and Pydantic models. Store complete normalized evidence in `evidence_payload jsonb`; store source debug data in `source_debug jsonb` on the batch for refresh recovery.
- [ ] Run the focused test and confirm it passes.

### Task 2: Staging Repository And Approval Service

**Files:**
- Create: `market_pulse_agents/repositories/collection_batch.py`
- Create: `market_pulse_agents/services/collection_review.py`
- Test: `tests/test_collection_review.py`

**Interfaces:**
- `SupabaseCollectionBatchRepository.create_batch(result) -> CollectionBatch`
- `get_batch(batch_id) -> CollectionBatch`
- `get_batch_detail(batch_id) -> CollectionBatchDetail`
- `claim_batch(batch_id) -> CollectionBatch`
- `complete_batch(batch_id, summary) -> CollectionBatch`
- `fail_batch(batch_id, error, summary) -> CollectionBatch`
- `ReviewedCollectionService.stage(result) -> SourceCollectionDebugResponse`
- `ReviewedCollectionService.ingest(batch_id) -> CollectionBatch`

- [ ] Write failing tests proving staging stores every Evidence item and never invokes RAG.
- [ ] Write failing tests proving approval passes the complete reconstructed Evidence list to RAG, returns stored completion for a repeated call, and rejects an already-ingesting batch.
- [ ] Run `python -m pytest tests/test_collection_review.py -q` and confirm missing interfaces fail.
- [ ] Implement batched item inserts, conditional status claim, evidence reconstruction, completion counters, and failed retry state.
- [ ] Run the focused tests and confirm they pass.

### Task 3: User Portal And API

**Files:**
- Modify: `market_pulse_agents/services/user_portal.py`
- Modify: `market_pulse_agents/api/routes.py`
- Test: `tests/test_collection_review_api.py`

**Interfaces:**
- Existing `POST /api/debug/source-collection/all` returns staged batch fields.
- `GET /api/debug/source-collection/batches/{batch_id}` returns `CollectionBatchDetail`.
- `POST /api/debug/source-collection/batches/{batch_id}/ingest` returns `CollectionBatch`.

- [ ] Write failing authenticated API tests for collection staging, detail retrieval, approval, and conflict mapping.
- [ ] Run the focused API tests and confirm the endpoints are absent.
- [ ] Inject one `ReviewedCollectionService` per authenticated portal and add the two endpoints.
- [ ] Map batch conflicts to HTTP 409 and repository failures to the existing Supabase error handling.
- [ ] Run focused API tests and confirm they pass.

### Task 4: Crawler Review UI

**Files:**
- Modify: `web/src/api.js`
- Modify: `web/src/main.jsx`
- Modify: `web/src/styles.css`

**Interfaces:**
- `fetchCollectionBatch(token, batchId)`
- `ingestCollectionBatch(token, batchId)`

- [ ] Add API client functions that transmit only the batch ID in the URL.
- [ ] Add `collect` and `ingest` loading states, batch status labels, whole-batch confirmation, approval command, completion counters, retry behavior, and a knowledge-base navigation command.
- [ ] Run `npm run build` in `web` and confirm a production bundle is generated.

### Task 5: Remote Migration And End-To-End Verification

**Files:**
- Modify: `README.md`

**Interfaces:**
- Supabase REST can read/write the new tables under the authenticated user's JWT.
- Local server remains available at `http://127.0.0.1:8001/`.

- [ ] Run the full Python test suite with `python -m pytest -q`.
- [ ] Run the frontend production build with `npm run build`.
- [ ] Apply the migration through available Supabase management access; if unavailable, expose the exact migration status without attempting DDL through a publishable key.
- [ ] Restart Uvicorn on port 8001 and verify `/api/health`.
- [ ] Run a collection-only check and confirm no model is loaded, then approve the batch and verify status/counters and RAG document creation.
- [ ] Document the manual-review workflow and future scheduler policy in `README.md`.
