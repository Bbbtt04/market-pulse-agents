alter table public.premarket_collection_batches
  add column if not exists curated_event_count integer not null default 0,
  add column if not exists duplicates_removed integer not null default 0,
  add column if not exists routine_events_skipped integer not null default 0;

notify pgrst, 'reload schema';
