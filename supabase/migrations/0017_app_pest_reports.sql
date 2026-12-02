-- 0017_app_pest_reports.sql
-- Community Pest Radar used by the mobile app (agro-ai-app and mobile_flutter) via Supabase.
-- The table was defined in agro-ai-app/supabase/migrations/0001_init.sql but never applied.
-- Rules (same intent as 0010_security_rls_hardening.sql):
--   * only signed-in users read reports, and never see who reported them (user_id not granted)
--   * a user can only insert reports as themselves
--   * nobody can edit or delete reports through the API
-- Safe to run more than once.

create table if not exists public.pest_reports (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  crop text not null check (char_length(crop) between 1 and 60),
  symptom text not null check (char_length(symptom) between 3 and 500),
  village text not null check (char_length(village) between 2 and 80),
  created_at timestamptz not null default now()
);

create index if not exists pest_reports_village_idx on public.pest_reports (lower(village));
create index if not exists pest_reports_created_idx on public.pest_reports (created_at desc);

alter table public.pest_reports enable row level security;

drop policy if exists "pest_reports_select_all" on public.pest_reports;
drop policy if exists "pest_reports_insert_all" on public.pest_reports;
drop policy if exists pest_reports_read_all on public.pest_reports;
drop policy if exists pest_reports_insert_own on public.pest_reports;
create policy pest_reports_read_all on public.pest_reports
  for select to authenticated using (true);
create policy pest_reports_insert_own on public.pest_reports
  for insert to authenticated with check (user_id = (select auth.uid()));

revoke all on public.pest_reports from anon, authenticated;
grant select (id, crop, symptom, village, created_at) on public.pest_reports to authenticated;
grant insert (user_id, crop, symptom, village) on public.pest_reports to authenticated;

notify pgrst, 'reload schema';
