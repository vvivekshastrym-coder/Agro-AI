-- 0016_app_farmer_profiles.sql
-- Mobile app farmer profile tables (read/written directly by agro-ai-app via Supabase with RLS).
--
-- Why not 0002_farmer_profiles.sql: it also creates public.farms / public.farm_crops, but the FastAPI
-- backend already owns tables with those names (text ids, linked to public.users, different columns).
-- The app's farm data therefore lives in farmer_farms / farmer_farm_crops instead.
-- Safe to run more than once.

create extension if not exists pgcrypto;

-- 1. Farmer profile (one row per Supabase auth user)
create table if not exists public.farmer_profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  full_name text not null,
  language text not null default 'English',
  state text,
  district text,
  taluk text,
  village text,
  notification_preferences jsonb not null default '{"sms": true, "whatsapp": true, "weather_alerts": true}'::jsonb,
  onboarding_status text not null default 'draft' check (onboarding_status in ('draft', 'complete')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- 2. Farms owned by the farmer (several land parcels allowed)
create table if not exists public.farmer_farms (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null default 'Main Farm',
  farming_types text[] not null default '{}',
  area_value numeric(10, 2),
  area_unit text check (area_unit in ('acres', 'hectares', 'guntas')),
  ownership text check (ownership in ('own', 'leased', 'tenant')),
  irrigation text[] not null default '{}',
  created_at timestamptz not null default now()
);

-- 3. Crops grown on each farm
create table if not exists public.farmer_farm_crops (
  id uuid primary key default gen_random_uuid(),
  farm_id uuid not null references public.farmer_farms(id) on delete cascade,
  crop_name text not null,
  area_value numeric(10, 2),
  sown_on date,
  created_at timestamptz not null default now()
);

create index if not exists farmer_profiles_village_idx on public.farmer_profiles (village);
create index if not exists farmer_farms_user_idx on public.farmer_farms (user_id);
create index if not exists farmer_farm_crops_farm_idx on public.farmer_farm_crops (farm_id);

alter table public.farmer_profiles enable row level security;
alter table public.farmer_farms enable row level security;
alter table public.farmer_farm_crops enable row level security;

-- RLS: a signed-in farmer can only see and change their own rows.
drop policy if exists "farmer_profiles_select_own" on public.farmer_profiles;
drop policy if exists "farmer_profiles_insert_own" on public.farmer_profiles;
drop policy if exists "farmer_profiles_update_own" on public.farmer_profiles;
drop policy if exists "farmer_profiles_delete_own" on public.farmer_profiles;
create policy "farmer_profiles_select_own" on public.farmer_profiles
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "farmer_profiles_insert_own" on public.farmer_profiles
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "farmer_profiles_update_own" on public.farmer_profiles
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "farmer_profiles_delete_own" on public.farmer_profiles
  for delete to authenticated using ((select auth.uid()) = user_id);

drop policy if exists "farmer_farms_select_own" on public.farmer_farms;
drop policy if exists "farmer_farms_insert_own" on public.farmer_farms;
drop policy if exists "farmer_farms_update_own" on public.farmer_farms;
drop policy if exists "farmer_farms_delete_own" on public.farmer_farms;
create policy "farmer_farms_select_own" on public.farmer_farms
  for select to authenticated using ((select auth.uid()) = user_id);
create policy "farmer_farms_insert_own" on public.farmer_farms
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy "farmer_farms_update_own" on public.farmer_farms
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy "farmer_farms_delete_own" on public.farmer_farms
  for delete to authenticated using ((select auth.uid()) = user_id);

drop policy if exists "farmer_farm_crops_select_own" on public.farmer_farm_crops;
drop policy if exists "farmer_farm_crops_insert_own" on public.farmer_farm_crops;
drop policy if exists "farmer_farm_crops_update_own" on public.farmer_farm_crops;
drop policy if exists "farmer_farm_crops_delete_own" on public.farmer_farm_crops;
create policy "farmer_farm_crops_select_own" on public.farmer_farm_crops
  for select to authenticated
  using (farm_id in (select id from public.farmer_farms where user_id = (select auth.uid())));
create policy "farmer_farm_crops_insert_own" on public.farmer_farm_crops
  for insert to authenticated
  with check (farm_id in (select id from public.farmer_farms where user_id = (select auth.uid())));
create policy "farmer_farm_crops_update_own" on public.farmer_farm_crops
  for update to authenticated
  using (farm_id in (select id from public.farmer_farms where user_id = (select auth.uid())))
  with check (farm_id in (select id from public.farmer_farms where user_id = (select auth.uid())));
create policy "farmer_farm_crops_delete_own" on public.farmer_farm_crops
  for delete to authenticated
  using (farm_id in (select id from public.farmer_farms where user_id = (select auth.uid())));

-- Only signed-in users get table access (anon gets nothing; RLS narrows to own rows).
revoke all on public.farmer_profiles, public.farmer_farms, public.farmer_farm_crops from anon;
grant select, insert, update, delete on public.farmer_profiles, public.farmer_farms, public.farmer_farm_crops to authenticated;

create or replace function public.set_farmer_profile_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists set_farmer_profiles_updated_at on public.farmer_profiles;
create trigger set_farmer_profiles_updated_at
  before update on public.farmer_profiles
  for each row execute function public.set_farmer_profile_updated_at();

-- Make PostgREST see the new tables immediately (fixes "not found in the schema cache").
notify pgrst, 'reload schema';
