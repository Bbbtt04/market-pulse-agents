create extension if not exists pgcrypto;

create table if not exists public.premarket_watchlist (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  symbol text not null,
  name text not null,
  aliases text[] not null default '{}',
  themes text[] not null default '{}',
  enabled boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index if not exists premarket_watchlist_user_symbol_enabled_idx
  on public.premarket_watchlist (user_id, symbol)
  where enabled;

create table if not exists public.premarket_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  trading_date date not null,
  status text not null check (status in ('running', 'completed', 'degraded', 'failed')),
  stock_count integer not null default 0,
  brief_count integer not null default 0,
  warning_count integer not null default 0,
  error text,
  created_at timestamptz not null default now(),
  finished_at timestamptz
);

create index if not exists premarket_runs_user_date_idx
  on public.premarket_runs (user_id, trading_date, created_at desc);

create table if not exists public.premarket_briefs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  run_id uuid references public.premarket_runs(id) on delete set null,
  trading_date date not null,
  stock_symbol text not null,
  stock_name text not null,
  title text not null,
  markdown text not null,
  evidence jsonb not null default '[]'::jsonb,
  warnings jsonb not null default '[]'::jsonb,
  status text not null check (status in ('completed', 'degraded', 'failed')),
  generated_at timestamptz not null default now()
);

create index if not exists premarket_briefs_user_date_idx
  on public.premarket_briefs (user_id, trading_date, generated_at desc);

create table if not exists public.premarket_source_statuses (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  run_id uuid references public.premarket_runs(id) on delete set null,
  source text not null,
  status text not null check (status in ('completed', 'degraded', 'failed')),
  fetched_count integer not null default 0,
  used_count integer not null default 0,
  error text,
  created_at timestamptz not null default now()
);

create index if not exists premarket_source_statuses_user_run_idx
  on public.premarket_source_statuses (user_id, run_id, created_at desc);

create table if not exists public.premarket_notification_settings (
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  channel text not null default 'feishu',
  enabled boolean not null default false,
  webhook_url text,
  webhook_url_masked text,
  updated_at timestamptz not null default now(),
  primary key (user_id, channel)
);

alter table public.premarket_watchlist enable row level security;
alter table public.premarket_runs enable row level security;
alter table public.premarket_briefs enable row level security;
alter table public.premarket_source_statuses enable row level security;
alter table public.premarket_notification_settings enable row level security;

grant select, insert, update, delete on public.premarket_watchlist to authenticated;
grant select, insert, update, delete on public.premarket_runs to authenticated;
grant select, insert, update, delete on public.premarket_briefs to authenticated;
grant select, insert, update, delete on public.premarket_source_statuses to authenticated;
grant select, insert, update, delete on public.premarket_notification_settings to authenticated;

create policy premarket_watchlist_select_own
  on public.premarket_watchlist for select
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_watchlist_insert_own
  on public.premarket_watchlist for insert
  to authenticated
  with check (auth.uid() = user_id);

create policy premarket_watchlist_update_own
  on public.premarket_watchlist for update
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create policy premarket_watchlist_delete_own
  on public.premarket_watchlist for delete
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_runs_select_own
  on public.premarket_runs for select
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_runs_insert_own
  on public.premarket_runs for insert
  to authenticated
  with check (auth.uid() = user_id);

create policy premarket_runs_update_own
  on public.premarket_runs for update
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create policy premarket_runs_delete_own
  on public.premarket_runs for delete
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_briefs_select_own
  on public.premarket_briefs for select
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_briefs_insert_own
  on public.premarket_briefs for insert
  to authenticated
  with check (auth.uid() = user_id);

create policy premarket_briefs_update_own
  on public.premarket_briefs for update
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create policy premarket_briefs_delete_own
  on public.premarket_briefs for delete
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_source_statuses_select_own
  on public.premarket_source_statuses for select
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_source_statuses_insert_own
  on public.premarket_source_statuses for insert
  to authenticated
  with check (auth.uid() = user_id);

create policy premarket_source_statuses_update_own
  on public.premarket_source_statuses for update
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create policy premarket_source_statuses_delete_own
  on public.premarket_source_statuses for delete
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_notification_settings_select_own
  on public.premarket_notification_settings for select
  to authenticated
  using (auth.uid() = user_id);

create policy premarket_notification_settings_insert_own
  on public.premarket_notification_settings for insert
  to authenticated
  with check (auth.uid() = user_id);

create policy premarket_notification_settings_update_own
  on public.premarket_notification_settings for update
  to authenticated
  using (auth.uid() = user_id)
  with check (auth.uid() = user_id);

create policy premarket_notification_settings_delete_own
  on public.premarket_notification_settings for delete
  to authenticated
  using (auth.uid() = user_id);

notify pgrst, 'reload schema';
