create table if not exists public.premarket_collection_batches (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  trace_id text not null,
  trading_date date not null,
  window_start timestamptz not null,
  window_end timestamptz not null,
  status text not null default 'awaiting_review'
    check (status in ('awaiting_review', 'ingesting', 'completed', 'failed')),
  source_count integer not null default 0,
  evidence_count integer not null default 0,
  documents_created integer not null default 0,
  documents_skipped integer not null default 0,
  chunks_created integer not null default 0,
  embeddings_created integer not null default 0,
  source_debug jsonb not null default '[]'::jsonb,
  approved_at timestamptz,
  completed_at timestamptz,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, trace_id)
);

create table if not exists public.premarket_collection_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  batch_id uuid not null references public.premarket_collection_batches(id) on delete cascade,
  evidence_hash text not null,
  source text not null,
  published_at timestamptz,
  evidence_payload jsonb not null,
  created_at timestamptz not null default now(),
  unique (batch_id, evidence_hash)
);

create index if not exists premarket_collection_batches_user_created_idx
  on public.premarket_collection_batches (user_id, created_at desc);
create index if not exists premarket_collection_batches_user_status_idx
  on public.premarket_collection_batches (user_id, status, created_at desc);
create index if not exists premarket_collection_items_batch_idx
  on public.premarket_collection_items (batch_id, created_at);

alter table public.premarket_collection_batches enable row level security;
alter table public.premarket_collection_items enable row level security;

grant select, insert, update, delete on public.premarket_collection_batches to authenticated;
grant select, insert, update, delete on public.premarket_collection_items to authenticated;

drop policy if exists premarket_collection_batches_select_own on public.premarket_collection_batches;
drop policy if exists premarket_collection_batches_insert_own on public.premarket_collection_batches;
drop policy if exists premarket_collection_batches_update_own on public.premarket_collection_batches;
drop policy if exists premarket_collection_batches_delete_own on public.premarket_collection_batches;
drop policy if exists premarket_collection_items_select_own on public.premarket_collection_items;
drop policy if exists premarket_collection_items_insert_own on public.premarket_collection_items;
drop policy if exists premarket_collection_items_update_own on public.premarket_collection_items;
drop policy if exists premarket_collection_items_delete_own on public.premarket_collection_items;

create policy premarket_collection_batches_select_own
  on public.premarket_collection_batches for select to authenticated
  using ((select auth.uid()) = user_id);
create policy premarket_collection_batches_insert_own
  on public.premarket_collection_batches for insert to authenticated
  with check ((select auth.uid()) = user_id);
create policy premarket_collection_batches_update_own
  on public.premarket_collection_batches for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);
create policy premarket_collection_batches_delete_own
  on public.premarket_collection_batches for delete to authenticated
  using ((select auth.uid()) = user_id);

create policy premarket_collection_items_select_own
  on public.premarket_collection_items for select to authenticated
  using ((select auth.uid()) = user_id);
create policy premarket_collection_items_insert_own
  on public.premarket_collection_items for insert to authenticated
  with check ((select auth.uid()) = user_id);
create policy premarket_collection_items_update_own
  on public.premarket_collection_items for update to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);
create policy premarket_collection_items_delete_own
  on public.premarket_collection_items for delete to authenticated
  using ((select auth.uid()) = user_id);

notify pgrst, 'reload schema';
