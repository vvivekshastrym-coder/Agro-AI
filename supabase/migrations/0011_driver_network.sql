-- 0011_driver_network.sql — Driver Partner Network, Phase 1 (registration & verification only).
-- Mirrors the SQLAlchemy models in backend/app/database/models.py (DriverProfile & friends).
-- Idempotent. The FastAPI backend (table owner) is the only writer in practice; RLS + column
-- grants below protect the Supabase REST API, which anyone holding the publishable key can call.
-- users.id is TEXT here (phone-OTP accounts are not auth.users), so ownership is
-- user_id = auth.uid()::text.

-- ── Roles ───────────────────────────────────────────────────────────────────
create table if not exists public.user_roles (
  id          text primary key default gen_random_uuid()::text,
  user_id     text not null references public.users(id) on delete cascade,
  role        varchar(20) not null check (role in ('farmer', 'driver', 'admin', 'support')),
  granted_by  text,
  created_at  timestamptz not null default now(),
  constraint uq_user_roles_user_role unique (user_id, role)
);
create index if not exists ix_user_roles_user_id on public.user_roles(user_id);

-- has_role(uid, role): server-side role check. admin/support also honour the admin_users table
-- (the existing source of truth for staff). Never reads user-editable profile columns.
create or replace function public.has_role(uid text, wanted text)
returns boolean
language sql
security definer
set search_path = public, pg_temp
stable
as $$
  select uid is not null and (
    exists (select 1 from public.user_roles r where r.user_id = uid and r.role = wanted)
    or (wanted = 'admin' and exists (
          select 1 from public.admin_users a where a.user_id = uid and a.is_active
            and a.role::text in ('super_admin', 'admin', 'supervisor')))
    or (wanted = 'support' and exists (
          select 1 from public.admin_users a where a.user_id = uid and a.is_active
            and a.role::text = 'support_agent'))
  );
$$;
revoke all on function public.has_role(text, text) from public;
grant execute on function public.has_role(text, text) to authenticated, service_role;

create or replace function public.is_driver_staff()
returns boolean language sql security definer set search_path = public, pg_temp stable as $$
  select public.has_role((select auth.uid())::text, 'admin') or public.has_role((select auth.uid())::text, 'support');
$$;
revoke all on function public.is_driver_staff() from public;
grant execute on function public.is_driver_staff() to authenticated, service_role;

-- ── Lookups ─────────────────────────────────────────────────────────────────
create table if not exists public.driver_vehicle_types (
  key               varchar(40) primary key check (key ~ '^[a-z][a-z0-9_]{2,39}$'),
  label             varchar(80) not null,
  requires_fitness  boolean not null default true,
  requires_permit   boolean not null default true,
  sort_order        integer not null default 100,
  is_active         boolean not null default true
);
insert into public.driver_vehicle_types (key, label, requires_fitness, requires_permit, sort_order) values
  ('bike_scooter', 'Bike / Scooter', false, false, 10),
  ('auto_mini', 'Auto / Tata Ace Mini', true, true, 20),
  ('pickup', 'Pickup (Bolero / Tata 407)', true, true, 30),
  ('mini_truck', 'Mini truck', true, true, 40),
  ('truck', 'Truck', true, true, 50),
  ('refrigerated_truck', 'Refrigerated truck', true, true, 60),
  ('tractor_trolley', 'Tractor-trolley', false, false, 70)
on conflict (key) do nothing;
-- Goods types (with the restricted "agrochemicals" flag), states and languages are code constants
-- in backend/app/services/driver_network.py, served by GET /api/drivers/config.

-- ── Core tables ─────────────────────────────────────────────────────────────
create table if not exists public.driver_profiles (
  id                       text primary key default gen_random_uuid()::text,
  user_id                  text not null unique references public.users(id) on delete cascade,
  full_name                varchar(120),
  phone                    varchar(15) check (phone is null or phone ~ '^\+91[6-9][0-9]{9}$'),
  phone_verified           boolean not null default false,
  alt_phone                varchar(15) check (alt_phone is null or alt_phone ~ '^\+91[6-9][0-9]{9}$'),
  date_of_birth            timestamp,
  gender                   varchar(20) check (gender is null or gender in ('female', 'male', 'other', 'prefer_not_to_say')),
  photo_document_id        text,
  address_line             varchar(300),
  village_or_area          varchar(120),
  district                 varchar(80),
  state                    varchar(80),
  pincode                  varchar(6) check (pincode is null or pincode ~ '^[1-9][0-9]{5}$'),
  languages                jsonb not null default '[]'::jsonb,
  experience_years         integer check (experience_years is null or experience_years between 0 and 60),
  aadhaar_last4            varchar(4) check (aadhaar_last4 is null or aadhaar_last4 ~ '^[0-9]{4}$'),
  licence_number           varchar(30) check (licence_number is null or licence_number ~ '^[A-Z]{2}[0-9]{2}[0-9A-Z]{9,14}$'),
  licence_class            jsonb not null default '[]'::jsonb,
  licence_expiry           timestamp,
  status                   varchar(20) not null default 'draft'
                             check (status in ('draft', 'submitted', 'under_review', 'needs_info', 'approved', 'rejected', 'suspended')),
  status_reason            text,
  internal_notes           jsonb not null default '[]'::jsonb,   -- admin only
  risk_flags               jsonb not null default '[]'::jsonb,   -- admin only
  submitted_at             timestamptz,
  reviewed_at              timestamptz,
  reviewed_by              text,
  terms_accepted_at        timestamptz,
  consent_version          varchar(20),
  background_check_consent boolean not null default false,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now(),
  constraint ck_driver_profiles_adult check (date_of_birth is null or date_of_birth <= (submitted_at - interval '18 years') or submitted_at is null),
  constraint ck_driver_profiles_submitted_has_consent check (submitted_at is null or terms_accepted_at is not null)
);
create index if not exists ix_driver_profiles_status   on public.driver_profiles(status);
create index if not exists ix_driver_profiles_district on public.driver_profiles(district);
create index if not exists ix_driver_profiles_pincode  on public.driver_profiles(pincode);
create index if not exists ix_driver_profiles_phone    on public.driver_profiles(phone);
create index if not exists ix_driver_profiles_licence  on public.driver_profiles(licence_number);

create table if not exists public.driver_vehicles (
  id                   text primary key default gen_random_uuid()::text,
  driver_id            text not null references public.driver_profiles(id) on delete cascade,
  vehicle_type         varchar(40) not null references public.driver_vehicle_types(key),
  registration_number  varchar(12) not null
                         check (registration_number ~ '^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[0-9]{2}BH[0-9]{4}[A-Z]{1,2})$'),
  make_model           varchar(80),
  year                 integer check (year is null or year between 1990 and 2100),  -- "<= next year" enforced in API
  capacity_kg          integer check (capacity_kg is null or (capacity_kg > 0 and capacity_kg <= 60000)),
  body_type            varchar(20) check (body_type is null or body_type in ('open', 'closed', 'refrigerated', 'tipper')),
  has_refrigeration    boolean not null default false,
  insurance_expiry     timestamp,
  fitness_expiry       timestamp,
  permit_expiry        timestamp,
  status               varchar(20) not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  status_reason        text,
  reviewed_by          text,
  reviewed_at          timestamptz,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);
-- Not unique: the same number on two accounts is FLAGGED for admin review, not silently rejected.
create index if not exists ix_driver_vehicles_driver_id    on public.driver_vehicles(driver_id);
create index if not exists ix_driver_vehicles_type         on public.driver_vehicles(vehicle_type);
create index if not exists ix_driver_vehicles_registration on public.driver_vehicles(registration_number);

create table if not exists public.driver_kyc_documents (
  id                  text primary key default gen_random_uuid()::text,
  driver_id           text not null references public.driver_profiles(id) on delete cascade,
  vehicle_id          text references public.driver_vehicles(id) on delete cascade,
  doc_type            varchar(30) not null check (doc_type in (
                        'profile_photo', 'driving_licence', 'aadhaar_masked', 'pan', 'bank_proof', 'police_verification', 'other',
                        'rc', 'insurance', 'fitness', 'permit', 'vehicle_photo')),
  side                varchar(10) check (side is null or side in ('front', 'back', 'side')),
  masked_number       varchar(30) check (masked_number is null or masked_number ~ '^X+[0-9]{4}$'),  -- never a full Aadhaar
  storage_key         varchar(300) not null,
  content_type        varchar(40) not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
  size_bytes          integer not null check (size_bytes > 0 and size_bytes <= 5242880),
  expiry_date         timestamp,
  status              varchar(20) not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  verified_by         text,
  verified_at         timestamptz,
  rejection_reason    text,
  expiry_notified_at  timestamptz,
  created_at          timestamptz not null default now(),
  constraint ck_vehicle_docs_have_vehicle check (
    (doc_type in ('rc', 'insurance', 'fitness', 'permit', 'vehicle_photo')) = (vehicle_id is not null))
);
create index if not exists ix_driver_kyc_documents_driver_id  on public.driver_kyc_documents(driver_id);
create index if not exists ix_driver_kyc_documents_vehicle_id on public.driver_kyc_documents(vehicle_id);
create index if not exists ix_driver_kyc_documents_doc_type   on public.driver_kyc_documents(doc_type);

-- Phase 1 stores NO full bank account number (decision 2026-11-30).
create table if not exists public.driver_bank_details (
  id                   text primary key default gen_random_uuid()::text,
  driver_id            text not null unique references public.driver_profiles(id) on delete cascade,
  account_holder_name  varchar(120),
  upi_id               varchar(80) check (upi_id is null or upi_id ~ '^[a-zA-Z0-9._-]{2,64}@[a-zA-Z][a-zA-Z0-9]{1,63}$'),
  ifsc                 varchar(11) check (ifsc is null or ifsc ~ '^[A-Z]{4}0[A-Z0-9]{6}$'),
  account_last4        varchar(4) check (account_last4 is null or account_last4 ~ '^[0-9]{4}$'),
  verified             boolean not null default false,
  updated_at           timestamptz not null default now()
);

create table if not exists public.driver_service_areas (
  id                 text primary key default gen_random_uuid()::text,
  driver_id          text not null references public.driver_profiles(id) on delete cascade,
  state              varchar(80) not null,
  district           varchar(80) not null,
  pincodes           jsonb not null default '[]'::jsonb,
  accepts_intercity  boolean not null default false,
  max_km_per_trip    integer check (max_km_per_trip is null or max_km_per_trip between 1 and 3000)
);
create index if not exists ix_driver_service_areas_driver_id on public.driver_service_areas(driver_id);
create index if not exists ix_driver_service_areas_district  on public.driver_service_areas(district);

create table if not exists public.driver_goods_types (
  id          text primary key default gen_random_uuid()::text,
  driver_id   text not null references public.driver_profiles(id) on delete cascade,
  goods_type  varchar(30) not null check (goods_type in (
                'vegetables', 'fruits', 'grains', 'dairy', 'livestock_feed', 'fertiliser', 'farm_equipment', 'general', 'agrochemicals')),
  constraint uq_driver_goods_type unique (driver_id, goods_type)
);
create index if not exists ix_driver_goods_types_driver_id on public.driver_goods_types(driver_id);

-- Phase 2 placeholder. Only approved drivers may ever be online.
create table if not exists public.driver_availability (
  driver_id     text primary key references public.driver_profiles(id) on delete cascade,
  is_online     boolean not null default false,
  last_seen_at  timestamptz,
  last_lat      double precision,
  last_lng      double precision
);

create table if not exists public.driver_notifications (
  id          text primary key default gen_random_uuid()::text,
  user_id     text not null references public.users(id) on delete cascade,
  kind        varchar(40) not null,
  title       varchar(150) not null,
  body        text,
  read_at     timestamptz,
  created_at  timestamptz not null default now()
);
create index if not exists ix_driver_notifications_user_id on public.driver_notifications(user_id);

create table if not exists public.logistics_waitlist (
  id          text primary key default gen_random_uuid()::text,
  user_id     text references public.users(id) on delete set null,
  name        varchar(120),
  phone       varchar(15) not null check (phone ~ '^\+91[6-9][0-9]{9}$'),
  district    varchar(80),
  state       varchar(80),
  wants       varchar(20) not null check (wants in ('driver', 'farmer_booking')),
  created_at  timestamptz not null default now(),
  constraint uq_waitlist_phone_wants unique (phone, wants)
);
create index if not exists ix_logistics_waitlist_user_id on public.logistics_waitlist(user_id);

create table if not exists public.driver_submission_attempts (
  id          text primary key default gen_random_uuid()::text,
  user_id     text not null references public.users(id) on delete cascade,
  created_at  timestamptz not null default now()
);
create index if not exists ix_driver_submission_attempts_user_id    on public.driver_submission_attempts(user_id);
create index if not exists ix_driver_submission_attempts_created_at on public.driver_submission_attempts(created_at);

-- ── updated_at triggers ─────────────────────────────────────────────────────
create or replace function public.driver_network_touch_updated_at()
returns trigger language plpgsql set search_path = public, pg_temp as $$
begin
  new.updated_at := now();
  return new;
end $$;

do $$
declare t text;
begin
  foreach t in array array['driver_profiles', 'driver_vehicles', 'driver_bank_details'] loop
    execute format('drop trigger if exists trg_%1$s_updated_at on public.%1$s', t);
    execute format('create trigger trg_%1$s_updated_at before update on public.%1$s
                    for each row execute function public.driver_network_touch_updated_at()', t);
  end loop;
end $$;

-- Guard direct API edits by a driver: no status/verification changes, no identity edits after
-- first submission, no edits at all outside draft/needs_info/rejected. Backend connections have
-- no JWT (auth.uid() is null) and staff are exempt.
create or replace function public.driver_profiles_guard()
returns trigger language plpgsql security definer set search_path = public, pg_temp as $$
declare caller text := (select auth.uid())::text;
begin
  if caller is null or public.is_driver_staff() then
    return new;
  end if;
  if old.status not in ('draft', 'needs_info', 'rejected') then
    raise exception 'application is locked while under review';
  end if;
  if new.status is distinct from old.status or new.status_reason is distinct from old.status_reason
     or new.submitted_at is distinct from old.submitted_at or new.reviewed_at is distinct from old.reviewed_at
     or new.reviewed_by is distinct from old.reviewed_by or new.phone_verified is distinct from old.phone_verified
     or new.internal_notes is distinct from old.internal_notes or new.risk_flags is distinct from old.risk_flags
     or new.user_id is distinct from old.user_id then
    raise exception 'status and verification fields can only be changed by Agro AI staff';
  end if;
  if old.submitted_at is not null and (new.full_name is distinct from old.full_name
     or new.date_of_birth is distinct from old.date_of_birth or new.licence_number is distinct from old.licence_number
     or new.phone is distinct from old.phone) then
    raise exception 'identity fields cannot be changed after submission';
  end if;
  return new;
end $$;
drop trigger if exists trg_driver_profiles_guard on public.driver_profiles;
create trigger trg_driver_profiles_guard before update on public.driver_profiles
  for each row execute function public.driver_profiles_guard();

-- ── Row Level Security ──────────────────────────────────────────────────────
alter table public.user_roles                 enable row level security;
alter table public.driver_vehicle_types       enable row level security;
alter table public.driver_profiles            enable row level security;
alter table public.driver_vehicles            enable row level security;
alter table public.driver_kyc_documents       enable row level security;
alter table public.driver_bank_details        enable row level security;
alter table public.driver_service_areas       enable row level security;
alter table public.driver_goods_types         enable row level security;
alter table public.driver_availability        enable row level security;
alter table public.driver_notifications       enable row level security;
alter table public.logistics_waitlist         enable row level security;
alter table public.driver_submission_attempts enable row level security;

-- Start from zero privileges for API roles on every new table, then grant precisely.
revoke all on public.user_roles, public.driver_vehicle_types, public.driver_profiles, public.driver_vehicles,
  public.driver_kyc_documents, public.driver_bank_details, public.driver_service_areas, public.driver_goods_types,
  public.driver_availability, public.driver_notifications, public.logistics_waitlist,
  public.driver_submission_attempts from anon, authenticated;

-- user_roles: read own; no client can ever write a role.
drop policy if exists user_roles_read_own on public.user_roles;
create policy user_roles_read_own on public.user_roles for select to authenticated
  using (user_id = (select auth.uid())::text or public.is_driver_staff());
grant select on public.user_roles to authenticated;

-- vehicle types: public read; admin write.
drop policy if exists driver_vehicle_types_read on public.driver_vehicle_types;
create policy driver_vehicle_types_read on public.driver_vehicle_types for select to anon, authenticated using (true);
drop policy if exists driver_vehicle_types_admin_write on public.driver_vehicle_types;
create policy driver_vehicle_types_admin_write on public.driver_vehicle_types for all to authenticated
  using (public.has_role((select auth.uid())::text, 'admin'))
  with check (public.has_role((select auth.uid())::text, 'admin'));
grant select on public.driver_vehicle_types to anon, authenticated;
grant insert, update on public.driver_vehicle_types to authenticated;

-- driver_profiles
drop policy if exists driver_profiles_select on public.driver_profiles;
create policy driver_profiles_select on public.driver_profiles for select to authenticated
  using (user_id = (select auth.uid())::text or public.is_driver_staff());
drop policy if exists driver_profiles_insert_own on public.driver_profiles;
create policy driver_profiles_insert_own on public.driver_profiles for insert to authenticated
  with check (user_id = (select auth.uid())::text and status = 'draft' and submitted_at is null and not phone_verified);
drop policy if exists driver_profiles_update_own on public.driver_profiles;
create policy driver_profiles_update_own on public.driver_profiles for update to authenticated
  using (user_id = (select auth.uid())::text and status in ('draft', 'needs_info', 'rejected'))
  with check (user_id = (select auth.uid())::text);
-- Column grants: admin-only columns are not readable through the API at all.
grant select (id, user_id, full_name, phone, phone_verified, alt_phone, date_of_birth, gender, photo_document_id,
              address_line, village_or_area, district, state, pincode, languages, experience_years, aadhaar_last4,
              licence_number, licence_class, licence_expiry, status, status_reason, submitted_at, reviewed_at,
              terms_accepted_at, consent_version, background_check_consent, created_at, updated_at)
  on public.driver_profiles to authenticated;
grant insert (user_id, full_name, alt_phone, date_of_birth, gender, address_line, village_or_area, district, state,
              pincode, languages, experience_years)
  on public.driver_profiles to authenticated;
grant update (full_name, alt_phone, date_of_birth, gender, address_line, village_or_area, district, state, pincode,
              languages, experience_years, aadhaar_last4, licence_number, licence_class, licence_expiry)
  on public.driver_profiles to authenticated;

-- Child tables: owner reads; owner writes only while the application is editable; staff read all.
do $$
declare t text;
begin
  foreach t in array array['driver_vehicles', 'driver_kyc_documents', 'driver_bank_details',
                           'driver_service_areas', 'driver_goods_types', 'driver_availability'] loop
    execute format('drop policy if exists %1$s_select on public.%1$s', t);
    execute format($p$create policy %1$s_select on public.%1$s for select to authenticated using (
      public.is_driver_staff() or exists (select 1 from public.driver_profiles p
        where p.id = %1$s.driver_id and p.user_id = (select auth.uid())::text))$p$, t);
    execute format('grant select on public.%1$s to authenticated', t);
  end loop;
  foreach t in array array['driver_vehicles', 'driver_kyc_documents', 'driver_bank_details',
                           'driver_service_areas', 'driver_goods_types'] loop
    execute format('drop policy if exists %1$s_owner_write on public.%1$s', t);
    execute format($p$create policy %1$s_owner_write on public.%1$s for all to authenticated
      using (exists (select 1 from public.driver_profiles p where p.id = %1$s.driver_id
        and p.user_id = (select auth.uid())::text and p.status in ('draft', 'needs_info', 'rejected')))
      with check (exists (select 1 from public.driver_profiles p where p.id = %1$s.driver_id
        and p.user_id = (select auth.uid())::text and p.status in ('draft', 'needs_info', 'rejected')))$p$, t);
    execute format('grant delete on public.%1$s to authenticated', t);
  end loop;
end $$;
-- Write grants exclude every status / verification column.
grant insert (driver_id, vehicle_type, registration_number, make_model, year, capacity_kg, body_type, has_refrigeration,
              insurance_expiry, fitness_expiry, permit_expiry) on public.driver_vehicles to authenticated;
grant update (vehicle_type, registration_number, make_model, year, capacity_kg, body_type, has_refrigeration,
              insurance_expiry, fitness_expiry, permit_expiry) on public.driver_vehicles to authenticated;
grant insert (driver_id, vehicle_id, doc_type, side, masked_number, storage_key, content_type, size_bytes, expiry_date)
  on public.driver_kyc_documents to authenticated;
grant insert (driver_id, account_holder_name, upi_id, ifsc, account_last4) on public.driver_bank_details to authenticated;
grant update (account_holder_name, upi_id, ifsc, account_last4) on public.driver_bank_details to authenticated;
grant insert, update on public.driver_service_areas to authenticated;
grant insert on public.driver_goods_types to authenticated;
-- driver_availability: read-only for drivers (set by the server in Phase 2, approved drivers only).

-- notifications: own read; may only mark as read.
drop policy if exists driver_notifications_own on public.driver_notifications;
create policy driver_notifications_own on public.driver_notifications for select to authenticated
  using (user_id = (select auth.uid())::text);
drop policy if exists driver_notifications_mark_read on public.driver_notifications;
create policy driver_notifications_mark_read on public.driver_notifications for update to authenticated
  using (user_id = (select auth.uid())::text) with check (user_id = (select auth.uid())::text);
grant select on public.driver_notifications to authenticated;
grant update (read_at) on public.driver_notifications to authenticated;

-- waitlist: any signed-in user inserts their own row; only admin reads.
drop policy if exists logistics_waitlist_insert_own on public.logistics_waitlist;
create policy logistics_waitlist_insert_own on public.logistics_waitlist for insert to authenticated
  with check (user_id = (select auth.uid())::text);
drop policy if exists logistics_waitlist_admin_read on public.logistics_waitlist;
create policy logistics_waitlist_admin_read on public.logistics_waitlist for select to authenticated
  using (public.has_role((select auth.uid())::text, 'admin'));
grant insert (user_id, name, phone, district, state, wants) on public.logistics_waitlist to authenticated;
grant select on public.logistics_waitlist to authenticated;

-- driver_submission_attempts: backend only (RLS on, no policies, no grants).

-- ── Storage: private bucket driver-docs ─────────────────────────────────────
do $$
begin
  if to_regclass('storage.buckets') is not null then
    insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    values ('driver-docs', 'driver-docs', false, 5242880,
            array['image/jpeg', 'image/png', 'image/webp', 'application/pdf'])
    on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
                                   allowed_mime_types = excluded.allowed_mime_types;
  end if;
  if to_regclass('storage.objects') is not null then
    execute 'drop policy if exists driver_docs_owner_read on storage.objects';
    execute $p$create policy driver_docs_owner_read on storage.objects for select to authenticated using (
      bucket_id = 'driver-docs' and (storage.foldername(name))[1] = (select auth.uid())::text)$p$;
    execute 'drop policy if exists driver_docs_owner_upload on storage.objects';
    execute $p$create policy driver_docs_owner_upload on storage.objects for insert to authenticated with check (
      bucket_id = 'driver-docs' and (storage.foldername(name))[1] = (select auth.uid())::text)$p$;
    execute 'drop policy if exists driver_docs_staff_read on storage.objects';
    execute $p$create policy driver_docs_staff_read on storage.objects for select to authenticated using (
      bucket_id = 'driver-docs' and public.is_driver_staff())$p$;
    -- No anon policy, no update/delete policies: the backend (service key) manages replacements.
  end if;
end $$;
