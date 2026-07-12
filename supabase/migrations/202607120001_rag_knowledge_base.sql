create extension if not exists vector with schema extensions;

alter table if exists public.premarket_briefs
  add column if not exists rag_trace_id text;

create table if not exists public.rag_knowledge_bases (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  slug text not null,
  name text not null,
  description text,
  visibility text not null default 'private' check (visibility in ('private', 'shared')),
  embedding_model text not null,
  embedding_dimensions integer not null check (embedding_dimensions > 0),
  document_count integer not null default 0,
  chunk_count integer not null default 0,
  last_ingested_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, slug)
);

create table if not exists public.rag_documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.rag_knowledge_bases(id) on delete cascade,
  source text not null,
  source_type text not null,
  title text not null,
  raw_text text not null default '',
  url text,
  author text,
  published_at timestamptz,
  stock_codes text[] not null default '{}',
  boards text[] not null default '{}',
  checksum text not null,
  status text not null default 'processing' check (status in ('pending', 'processing', 'completed', 'failed')),
  metadata jsonb not null default '{}'::jsonb,
  chunk_count integer not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, knowledge_base_id, checksum)
);

create table if not exists public.rag_chunks (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  knowledge_base_id uuid not null references public.rag_knowledge_bases(id) on delete cascade,
  document_id uuid not null references public.rag_documents(id) on delete cascade,
  chunk_index integer not null,
  content text not null,
  token_count integer not null default 0,
  page_number integer,
  embedding extensions.vector(384) not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  unique (document_id, chunk_index)
);

create table if not exists public.rag_ingestion_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  knowledge_base_id uuid references public.rag_knowledge_bases(id) on delete set null,
  document_id uuid references public.rag_documents(id) on delete set null,
  trace_id text not null,
  stock_code text,
  status text not null check (status in ('running', 'completed', 'degraded', 'failed')),
  fetched_count integer not null default 0,
  chunk_count integer not null default 0,
  embedded_count integer not null default 0,
  error text,
  started_at timestamptz not null default now(),
  finished_at timestamptz
);

create table if not exists public.rag_retrieval_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  knowledge_base_id uuid references public.rag_knowledge_bases(id) on delete set null,
  trace_id text not null,
  query text not null,
  stock_code text,
  top_k integer not null default 8,
  match_count integer not null default 0,
  match_ids jsonb not null default '[]'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists rag_documents_user_kb_created_idx
  on public.rag_documents (user_id, knowledge_base_id, created_at desc);
create index if not exists rag_documents_stock_codes_idx
  on public.rag_documents using gin (stock_codes);
create index if not exists rag_chunks_user_kb_idx
  on public.rag_chunks (user_id, knowledge_base_id);
create index if not exists rag_chunks_stock_codes_idx
  on public.rag_chunks using gin ((metadata -> 'stock_codes'));
-- HNSW is an optional performance optimization. Older pgvector versions may
-- not expose the access method yet, so it must not block schema initialization.
do $$
begin
  begin
    execute 'create index if not exists rag_chunks_embedding_hnsw_idx on public.rag_chunks using hnsw (embedding vector_cosine_ops)';
  exception when others then
    raise notice 'Skipping optional RAG HNSW index: %', sqlerrm;
  end;
end
$$;

drop function if exists public.match_rag_chunks(extensions.vector, double precision, integer, text, uuid);

create or replace function public.match_rag_chunks(
  query_embedding extensions.vector(384),
  match_threshold double precision default 0.12,
  match_count integer default 8,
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

alter table public.rag_knowledge_bases enable row level security;
alter table public.rag_documents enable row level security;
alter table public.rag_chunks enable row level security;
alter table public.rag_ingestion_runs enable row level security;
alter table public.rag_retrieval_runs enable row level security;

grant select, insert, update, delete on public.rag_knowledge_bases to authenticated;
grant select, insert, update, delete on public.rag_documents to authenticated;
grant select, insert, update, delete on public.rag_chunks to authenticated;
grant select, insert, update, delete on public.rag_ingestion_runs to authenticated;
grant select, insert, update, delete on public.rag_retrieval_runs to authenticated;
grant execute on function public.match_rag_chunks(extensions.vector, double precision, integer, text, uuid, timestamptz, timestamptz) to authenticated;

drop policy if exists rag_knowledge_bases_select_own on public.rag_knowledge_bases;
drop policy if exists rag_knowledge_bases_insert_own on public.rag_knowledge_bases;
drop policy if exists rag_knowledge_bases_update_own on public.rag_knowledge_bases;
drop policy if exists rag_knowledge_bases_delete_own on public.rag_knowledge_bases;
drop policy if exists rag_documents_select_own on public.rag_documents;
drop policy if exists rag_documents_insert_own on public.rag_documents;
drop policy if exists rag_documents_update_own on public.rag_documents;
drop policy if exists rag_documents_delete_own on public.rag_documents;
drop policy if exists rag_chunks_select_own on public.rag_chunks;
drop policy if exists rag_chunks_insert_own on public.rag_chunks;
drop policy if exists rag_chunks_update_own on public.rag_chunks;
drop policy if exists rag_chunks_delete_own on public.rag_chunks;
drop policy if exists rag_ingestion_runs_select_own on public.rag_ingestion_runs;
drop policy if exists rag_ingestion_runs_insert_own on public.rag_ingestion_runs;
drop policy if exists rag_ingestion_runs_update_own on public.rag_ingestion_runs;
drop policy if exists rag_ingestion_runs_delete_own on public.rag_ingestion_runs;
drop policy if exists rag_retrieval_runs_select_own on public.rag_retrieval_runs;
drop policy if exists rag_retrieval_runs_insert_own on public.rag_retrieval_runs;
drop policy if exists rag_retrieval_runs_update_own on public.rag_retrieval_runs;
drop policy if exists rag_retrieval_runs_delete_own on public.rag_retrieval_runs;

create policy rag_knowledge_bases_select_own on public.rag_knowledge_bases for select to authenticated using ((select auth.uid()) = user_id);
create policy rag_knowledge_bases_insert_own on public.rag_knowledge_bases for insert to authenticated with check ((select auth.uid()) = user_id);
create policy rag_knowledge_bases_update_own on public.rag_knowledge_bases for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy rag_knowledge_bases_delete_own on public.rag_knowledge_bases for delete to authenticated using ((select auth.uid()) = user_id);

create policy rag_documents_select_own on public.rag_documents for select to authenticated using ((select auth.uid()) = user_id);
create policy rag_documents_insert_own on public.rag_documents for insert to authenticated with check ((select auth.uid()) = user_id);
create policy rag_documents_update_own on public.rag_documents for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy rag_documents_delete_own on public.rag_documents for delete to authenticated using ((select auth.uid()) = user_id);

create policy rag_chunks_select_own on public.rag_chunks for select to authenticated using ((select auth.uid()) = user_id);
create policy rag_chunks_insert_own on public.rag_chunks for insert to authenticated with check ((select auth.uid()) = user_id);
create policy rag_chunks_update_own on public.rag_chunks for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy rag_chunks_delete_own on public.rag_chunks for delete to authenticated using ((select auth.uid()) = user_id);

create policy rag_ingestion_runs_select_own on public.rag_ingestion_runs for select to authenticated using ((select auth.uid()) = user_id);
create policy rag_ingestion_runs_insert_own on public.rag_ingestion_runs for insert to authenticated with check ((select auth.uid()) = user_id);
create policy rag_ingestion_runs_update_own on public.rag_ingestion_runs for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy rag_ingestion_runs_delete_own on public.rag_ingestion_runs for delete to authenticated using ((select auth.uid()) = user_id);

create policy rag_retrieval_runs_select_own on public.rag_retrieval_runs for select to authenticated using ((select auth.uid()) = user_id);
create policy rag_retrieval_runs_insert_own on public.rag_retrieval_runs for insert to authenticated with check ((select auth.uid()) = user_id);
create policy rag_retrieval_runs_update_own on public.rag_retrieval_runs for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy rag_retrieval_runs_delete_own on public.rag_retrieval_runs for delete to authenticated using ((select auth.uid()) = user_id);

notify pgrst, 'reload schema';
