# Market Event Curation Design

## Goal

Keep every collected article in the user-scoped staging batch, but persist vectors only for deduplicated all-market events and necessary announcement sections. Retrieve those events only when building briefs for a user's watchlist stocks.

## Curation Pipeline

1. Preserve every normalized Evidence row in `premarket_collection_items`.
2. Remove exact duplicates by evidence hash, canonical URL, normalized title, and normalized body hash.
3. Build near-duplicate candidates from Chinese character n-grams. Merge only records in a 36-hour window with conservative title similarity and compatible stock-code metadata.
4. Select one canonical source per event using authority, credibility, publication time, and content completeness.
5. Create one event Evidence record containing canonical title, entities/tags, compact factual body, key numbers retained from source text, and provenance metadata for every merged source.
6. For long announcements, retain only meaningful sections such as important notice, matter details, amounts, impact, and risk. Short news becomes one event chunk.
7. Send curated event Evidence records to the existing Qwen3 RAG ingestion service.

No generative LLM is required for curation. Thresholds and source ranking are deterministic and testable.

## Persistence And Metrics

The raw collection batch remains the review/audit source of truth. Add batch metrics for `curated_event_count` and `duplicates_removed`. RAG documents store event provenance in metadata, including member hashes, URLs, sources, duplicate count, and curation method.

## Retrieval

For each watchlist stock, construct a query from code, name, aliases, industry, and concepts. Search all curated events in the premarket time window rather than requiring the event to already contain that stock code. Hybrid dense/lexical retrieval, RRF, and Qwen3 reranking remain unchanged. Exact stock metadata still contributes to lexical ranking when available.

## Safety

- Never merge distinct announcements solely because they share boilerplate.
- When both records contain stock codes, only merge if the code sets overlap.
- Keep merged source provenance so the canonical event remains auditable.
- Use conservative similarity thresholds; uncertain items remain separate.
- Raw staged content is never deleted by curation.

## Success Criteria

- Whole-batch approval reports raw, curated, duplicate, document, and chunk counts.
- Only curated events and necessary announcement sections receive embeddings.
- Collection remains zero-token and zero-embedding.
- Watchlist retrieval can discover relevant all-market events without a pre-existing stock-code assignment.
- Existing and new tests, frontend production build, CUDA smoke, and local service health pass.
