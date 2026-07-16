-- Upgrade the reproducible chunk index from local hash vectors to Qwen3.
-- Source documents remain intact; chunks are rebuilt from rag_documents.raw_text.
create extension if not exists vector with schema extensions;
create extension if not exists pg_trgm with schema extensions;

drop function if exists public.match_rag_chunks(extensions.vector, double precision, integer, text, uuid, timestamptz, timestamptz);
drop function if exists public.match_rag_chunks_lexical(text, integer, text, uuid, timestamptz, timestamptz);
drop index if exists public.rag_chunks_embedding_hnsw_idx;
drop index if exists public.rag_chunks_content_trgm_idx;

-- Existing vectors cannot be dimensionally cast. The raw documents are the
-- source of truth, so only the derived index is reset.
delete from public.rag_chunks;
update public.rag_documents
set status = 'pending', chunk_count = 0, updated_at = now();
update public.rag_knowledge_bases
set embedding_model = 'Qwen/Qwen3-Embedding-0.6B',
    embedding_dimensions = 1024,
    chunk_count = 0,
    updated_at = now();

alter table public.rag_chunks
  alter column embedding type extensions.vector(1024);

alter table public.rag_retrieval_runs
  add column if not exists dense_match_count integer not null default 0,
  add column if not exists lexical_match_count integer not null default 0,
  add column if not exists reranker_model text;

do $$
begin
  begin
    execute 'create index if not exists rag_chunks_embedding_hnsw_idx '
      'on public.rag_chunks using hnsw (embedding vector_cosine_ops)';
  exception when others then
    raise notice 'Skipping optional RAG HNSW index: %', sqlerrm;
  end;
end
$$;

create index if not exists rag_chunks_content_trgm_idx
  on public.rag_chunks using gin (content extensions.gin_trgm_ops);

create or replace function public.match_rag_chunks(
  query_embedding extensions.vector(1024),
  match_threshold double precision default 0.20,
  match_count integer default 40,
  filter_stock_code text default null,
  filter_knowledge_base_id uuid default null,
  filter_published_after timestamptz default null,
  filter_published_before timestamptz default null
)
returns table (
  id uuid,
  document_id uuid,
  knowledge_base_id uuid,
  title text,
  content text,
  source text,
  source_type text,
  url text,
  stock_codes text[],
  published_at timestamptz,
  chunk_index integer,
  page_number integer,
  similarity double precision,
  metadata jsonb
)
language sql
stable
as $$
  select
    c.id,
    c.document_id,
    c.knowledge_base_id,
    d.title,
    c.content,
    d.source,
    d.source_type,
    d.url,
    d.stock_codes,
    d.published_at,
    c.chunk_index,
    c.page_number,
    1 - (c.embedding <=> query_embedding) as similarity,
    jsonb_build_object(
      'document_checksum', d.checksum,
      'document_status', d.status,
      'document_metadata', d.metadata
    ) || c.metadata as metadata
  from public.rag_chunks c
  join public.rag_documents d on d.id = c.document_id
  where c.user_id = (select auth.uid())
    and (filter_stock_code is null or filter_stock_code = any(d.stock_codes))
    and (filter_knowledge_base_id is null or c.knowledge_base_id = filter_knowledge_base_id)
    and (filter_published_after is null or d.published_at >= filter_published_after)
    and (filter_published_before is null or d.published_at <= filter_published_before)
    and 1 - (c.embedding <=> query_embedding) >= match_threshold
  order by c.embedding <=> query_embedding
  limit least(match_count, 50);
$$;

create or replace function public.match_rag_chunks_lexical(
  query_text text,
  match_count integer default 40,
  filter_stock_code text default null,
  filter_knowledge_base_id uuid default null,
  filter_published_after timestamptz default null,
  filter_published_before timestamptz default null
)
returns table (
  id uuid,
  document_id uuid,
  knowledge_base_id uuid,
  title text,
  content text,
  source text,
  source_type text,
  url text,
  stock_codes text[],
  published_at timestamptz,
  chunk_index integer,
  page_number integer,
  similarity double precision,
  metadata jsonb
)
language sql
stable
as $$
  with candidates as (
    select
      c.id,
      c.document_id,
      c.knowledge_base_id,
      d.title,
      c.content,
      d.source,
      d.source_type,
      d.url,
      d.stock_codes,
      d.published_at,
      c.chunk_index,
      c.page_number,
      greatest(
        extensions.similarity(lower(d.title), lower(query_text)),
        extensions.similarity(lower(c.content), lower(query_text)),
        coalesce((
          select max(greatest(
            extensions.similarity(lower(d.title), lower(term)),
            extensions.similarity(lower(c.content), lower(term)),
            case when term = any(d.stock_codes) then 1.0 else 0.0 end
          ))
          from unnest(regexp_split_to_array(trim(query_text), E'\\s+')) as term
          where length(term) >= 2
        ), 0.0)
      )::double precision as lexical_score,
      jsonb_build_object(
        'document_checksum', d.checksum,
        'document_status', d.status,
        'document_metadata', d.metadata
      ) || c.metadata as metadata
    from public.rag_chunks c
    join public.rag_documents d on d.id = c.document_id
    where c.user_id = (select auth.uid())
      and (filter_stock_code is null or filter_stock_code = any(d.stock_codes))
      and (filter_knowledge_base_id is null or c.knowledge_base_id = filter_knowledge_base_id)
      and (filter_published_after is null or d.published_at >= filter_published_after)
      and (filter_published_before is null or d.published_at <= filter_published_before)
  )
  select
    id, document_id, knowledge_base_id, title, content, source, source_type,
    url, stock_codes, published_at, chunk_index, page_number,
    lexical_score as similarity, metadata
  from candidates
  where lexical_score >= 0.08
  order by lexical_score desc, published_at desc nulls last
  limit least(match_count, 50);
$$;

grant execute on function public.match_rag_chunks(extensions.vector, double precision, integer, text, uuid, timestamptz, timestamptz)
  to authenticated;
grant execute on function public.match_rag_chunks_lexical(text, integer, text, uuid, timestamptz, timestamptz)
  to authenticated;

notify pgrst, 'reload schema';
