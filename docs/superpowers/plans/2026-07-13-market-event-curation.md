# Market Event Curation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reduce long-term RAG volume by deduplicating all-market articles into auditable event records before embedding, while allowing each watchlist stock to retrieve from the full event corpus.

**Architecture:** Add a deterministic `MarketEventCurator` between reviewed collection staging and `RAGService`. Raw rows stay untouched; curated Event Evidence records carry provenance and compact searchable text. Extend batch counters and make watchlist RAG retrieval query the full event window without a hard stock-code filter.

**Tech Stack:** Python 3.13, Pydantic 2, Supabase/Postgres, Qwen3 Embedding/Reranker, React 18, pytest.

## Tasks

### Task 1: Event Curation Core

- [ ] Add failing tests for exact deduplication, conservative near-duplicate merging, announcement isolation, canonical source selection, compact text, and provenance.
- [ ] Implement `market_pulse_agents/services/event_curation.py` with indexed n-gram candidate generation and union-find clustering.
- [ ] Verify focused curation tests.

### Task 2: Reviewed Ingestion Integration

- [ ] Add failing tests proving raw staging is unchanged and approval sends only curated events to RAG.
- [ ] Extend collection batch models and migration with curated/duplicate counters.
- [ ] Persist curation counters on completed or failed batches and expose them through the API.
- [ ] Verify collection review and migration tests.

### Task 3: Necessary-Content Chunking

- [ ] Add failing tests for one-chunk short events and section-aware long announcements.
- [ ] Update `chunk_document` to recognize curated-event metadata and retain meaningful announcement sections.
- [ ] Verify RAG chunk tests.

### Task 4: Full-Market Watchlist Retrieval

- [ ] Add a failing workflow test showing an unassigned thematic event is retrievable for a watchlist stock.
- [ ] Add an explicit RAG search option that preserves stock context but disables the SQL stock-code restriction.
- [ ] Use that option in the LangGraph watchlist retrieval node.
- [ ] Verify workflow and hybrid RAG tests.

### Task 5: UI And End-To-End Verification

- [ ] Display raw, curated, duplicate, document, and vector counts on the review page.
- [ ] Update documentation for raw/event/RAG layers.
- [ ] Run the full Python suite and frontend build.
- [ ] Apply the additive migration when management access is available, restart port 8001, and verify the existing failed batch can be retried with refreshed JWT.
