-- 0013 Logistics partners: secure transport-company registration on the 0009 tables, Application
-- IDs for drivers, and an RLS fix for 0009.
--
-- Additive and idempotent. Requires 0009 (dual logistics partners) and 0011 (driver network).
-- All writes go through the FastAPI backend (server-side validation, role checks, audit log).
-- Browser clients get SELECT on their OWN rows only; staff read through is_driver_staff().
-- Nothing here is writable by anon or authenticated API roles.

-- Adds a CHECK only if it is missing (keeps the file re-runnable). NOT VALID: legacy 0009 rows are
-- not re-checked; every new or updated row is.
create or replace function pg_temp.add_check(t regclass, n text, def text) returns void
language plpgsql as $f$
begin
  if not exists (select 1 from pg_constraint where conname = n and conrelid = t) then
    execute format('alter table %s add constraint %I %s not valid', t, n, def);
  end if;
end $f$;

-- ── 1. Roles: allow the transport_company grant ────────────────────────────
alter table public.user_roles drop constraint if exists user_roles_role_check;
alter table public.user_roles add constraint user_roles_role_check
  check (role in ('farmer', 'driver', 'transport_company', 'admin', 'support'));

-- ── 2. Applications: draft lifecycle, consent, admin-only fields ───────────
alter table public.logistics_partner_applications drop constraint if exists logistics_partner_applications_status_check;
alter table public.logistics_partner_applications add constraint logistics_partner_applications_status_check
  check (status in ('draft', 'pending', 'under_review', 'documents_required', 'approved', 'rejected', 'suspended'));
alter table public.logistics_partner_applications
  add column if not exists current_step     integer default 1,
  add column if not exists submitted_at     timestamptz,
  add column if not exists consent_version  varchar(20),
  add column if not exists consent_at       timestamptz,
  add column if not exists language         varchar(10),
  add column if not exists risk_flags       jsonb not null default '[]'::jsonb,
  add column if not exists internal_notes   jsonb not null default '[]'::jsonb;
alter table public.logistics_partner_applications alter column declaration_accepted set default false;
select pg_temp.add_check('public.logistics_partner_applications', 'lpa_application_id_format', $c$check (partner_type <> 'company' or application_id ~ '^AGL-[0-9]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$')$c$);
select pg_temp.add_check('public.logistics_partner_applications', 'lpa_step_range', $c$check (current_step between 1 and 9)$c$);
select pg_temp.add_check('public.logistics_partner_applications', 'lpa_submitted_has_consent', $c$check (partner_type <> 'company' or status = 'draft' or submitted_at is null or consent_at is not null)$c$);
create unique index if not exists uq_lpa_one_company_per_user on public.logistics_partner_applications(user_id)
  where partner_type = 'company' and user_id is not null;
create index if not exists ix_lpa_type_status_created on public.logistics_partner_applications(partner_type, status, created_at);
create index if not exists ix_lpa_submitted_at on public.logistics_partner_applications(submitted_at);

-- ── 3. Transport companies ─────────────────────────────────────────────────
alter table public.transport_companies
  alter column company_name drop not null,
  alter column business_type drop not null,
  alter column owner_name drop not null,
  alter column mobile drop not null,
  alter column state drop not null,
  alter column district drop not null;
alter table public.transport_companies
  add column if not exists application_pk           text references public.logistics_partner_applications(id) on delete cascade,
  add column if not exists trade_name               varchar(150),
  add column if not exists year_established         integer,
  add column if not exists operating_states         jsonb not null default '[]'::jsonb,
  add column if not exists taluk                    varchar(80),
  add column if not exists owner_designation        varchar(80),
  add column if not exists owner_email              varchar(150),
  add column if not exists owner_phone_verified_at  timestamptz,
  add column if not exists owner_id_last4           varchar(4),
  add column if not exists pan_masked               varchar(12),
  add column if not exists pan_fingerprint          varchar(64),
  add column if not exists years_in_agri_transport  integer,
  add column if not exists goods_types              jsonb not null default '[]'::jsonb,
  add column if not exists office_phone             varchar(15),
  add column if not exists whatsapp_phone           varchar(15),
  add column if not exists contact_email            varchar(150),
  add column if not exists support_contact_name     varchar(100),
  add column if not exists support_contact_phone    varchar(15),
  add column if not exists website                  varchar(200),
  add column if not exists total_vehicles_declared  integer,
  add column if not exists vehicle_type_counts      jsonb not null default '{}'::jsonb,
  add column if not exists refrigerated_count       integer,
  add column if not exists service_districts        jsonb not null default '[]'::jsonb,
  add column if not exists accepts_interstate       boolean not null default false,
  add column if not exists fleet_insurance_details  varchar(300),
  add column if not exists payout_upi_id            varchar(80),
  add column if not exists payout_ifsc              varchar(11),
  add column if not exists payout_account_last4     varchar(4),
  add column if not exists payout_account_holder    varchar(120);
create unique index if not exists uq_transport_companies_application_pk on public.transport_companies(application_pk)
  where application_pk is not null;
create index if not exists ix_transport_companies_status on public.transport_companies(verification_status);
create index if not exists ix_transport_companies_state_district on public.transport_companies(state, district);
create index if not exists ix_transport_companies_gstin on public.transport_companies(gstin);
create index if not exists ix_transport_companies_pan_fp on public.transport_companies(pan_fingerprint);
select pg_temp.add_check('public.transport_companies', 'tc_status_values', $c$check (verification_status in ('draft', 'pending', 'approved', 'rejected', 'suspended'))$c$);
select pg_temp.add_check('public.transport_companies', 'tc_pincode', $c$check (pincode is null or pincode ~ '^[1-9][0-9]{5}$')$c$);
select pg_temp.add_check('public.transport_companies', 'tc_gstin', $c$check (gstin is null or gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')$c$);
select pg_temp.add_check('public.transport_companies', 'tc_pan_masked', $c$check (pan_masked is null or pan_masked ~ '^XXXXXX[0-9]{3}[A-Z]$')$c$);
select pg_temp.add_check('public.transport_companies', 'tc_no_full_pan', $c$check (application_pk is null or pan is null)$c$);
select pg_temp.add_check('public.transport_companies', 'tc_year', $c$check (year_established is null or year_established between 1900 and extract(year from now())::int + 1)$c$);
select pg_temp.add_check('public.transport_companies', 'tc_phones', $c$check (
    (mobile is null or application_pk is null or mobile ~ '^\+91[6-9][0-9]{9}$') and
    (office_phone is null or office_phone ~ '^\+91[6-9][0-9]{9}$') and
    (whatsapp_phone is null or whatsapp_phone ~ '^\+91[6-9][0-9]{9}$') and
    (support_contact_phone is null or support_contact_phone ~ '^\+91[6-9][0-9]{9}$'))$c$);
select pg_temp.add_check('public.transport_companies', 'tc_payout_last4', $c$check ((payout_account_last4 is null or payout_account_last4 ~ '^[0-9]{4}$') and
           (owner_id_last4 is null or owner_id_last4 ~ '^[0-9]{4}$'))$c$);
select pg_temp.add_check('public.transport_companies', 'tc_counts', $c$check ((total_vehicles_declared is null or total_vehicles_declared > 0) and
           (refrigerated_count is null or refrigerated_count >= 0))$c$);

-- ── 4. Fleet vehicles: uniqueness among LIVE rows only ─────────────────────
alter table public.company_fleet_vehicles drop constraint if exists company_fleet_vehicles_registration_number_key;
alter table public.company_fleet_vehicles
  add column if not exists make_model         varchar(80),
  add column if not exists year               integer,
  add column if not exists capacity_kg        integer,
  add column if not exists body_type          varchar(20),
  add column if not exists ownership          varchar(10),
  add column if not exists has_refrigeration  boolean not null default false,
  add column if not exists rc_valid_until     date,
  add column if not exists insurance_expiry   date,
  add column if not exists fitness_expiry     date,
  add column if not exists permit_expiry      date;
create unique index if not exists uq_company_fleet_live_registration on public.company_fleet_vehicles(registration_number)
  where verification_status in ('pending', 'approved', 'suspended');
create index if not exists ix_company_fleet_company on public.company_fleet_vehicles(company_id);
create index if not exists ix_company_fleet_type on public.company_fleet_vehicles(vehicle_type);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_status_values', $c$check (verification_status in ('draft', 'pending', 'approved', 'rejected', 'suspended'))$c$);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_registration_format', $c$check (registration_number ~ '^([A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}|[0-9]{2}BH[0-9]{4}[A-Z]{1,2})$')$c$);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_capacity', $c$check (capacity_kg is null or (capacity_kg > 0 and capacity_kg <= 60000))$c$);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_year', $c$check (year is null or year between 1990 and extract(year from now())::int + 1)$c$);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_body', $c$check (body_type is null or body_type in ('open', 'closed', 'refrigerated', 'tipper'))$c$);
select pg_temp.add_check('public.company_fleet_vehicles', 'cfv_ownership', $c$check (ownership is null or ownership in ('own', 'leased'))$c$);

-- ── 5. Company drivers ─────────────────────────────────────────────────────
alter table public.company_drivers
  add column if not exists licence_class        jsonb not null default '[]'::jsonb,
  add column if not exists assigned_vehicle_id  text references public.company_fleet_vehicles(id) on delete set null;
create unique index if not exists uq_company_drivers_live_licence on public.company_drivers(driving_licence_number)
  where verification_status in ('pending', 'approved', 'suspended');
create index if not exists ix_company_drivers_company on public.company_drivers(company_id);
select pg_temp.add_check('public.company_drivers', 'cd_status_values', $c$check (verification_status in ('draft', 'pending', 'approved', 'rejected', 'suspended'))$c$);
select pg_temp.add_check('public.company_drivers', 'cd_licence_format', $c$check (driving_licence_number ~ '^[A-Z]{2}[0-9]{2}[0-9A-Z]{9,14}$')$c$);

-- ── 6. Company documents (private; versions kept) ──────────────────────────
create table if not exists public.logistics_company_documents (
  id              text primary key default gen_random_uuid()::text,
  application_pk  text not null references public.logistics_partner_applications(id) on delete cascade,
  owner_kind      varchar(10) not null check (owner_kind in ('company', 'vehicle', 'driver')),
  owner_id        text,
  doc_type        varchar(40) not null check (doc_type in (
                    'owner_photo', 'owner_id_masked', 'pan_card', 'gst_certificate', 'registration_certificate',
                    'transport_licence', 'fleet_insurance', 'address_proof', 'authorisation_letter', 'bank_proof',
                    'rc', 'insurance', 'fitness', 'permit', 'vehicle_photo', 'driving_licence')),
  side            varchar(10) check (side is null or side in ('front', 'back', 'side', 'loading')),
  storage_key     varchar(300) not null,
  content_type    varchar(40) not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
  size_bytes      integer not null check (size_bytes > 0 and size_bytes <= 5242880),
  masked_number   varchar(20),
  expiry_date     date,
  status          varchar(12) not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  rejection_reason text,
  verified_by     text,
  verified_at     timestamptz,
  superseded_at   timestamptz,
  created_at      timestamptz not null default now(),
  constraint lcd_owner_matches_kind check ((owner_kind = 'company') = (owner_id is null))
);
create index if not exists ix_lcd_application on public.logistics_company_documents(application_pk);
create index if not exists ix_lcd_owner on public.logistics_company_documents(owner_id);
create index if not exists ix_lcd_status on public.logistics_company_documents(status);

-- ── 7. Driver applications get a human-readable reference ──────────────────
alter table public.driver_profiles add column if not exists application_ref varchar(20);
create unique index if not exists uq_driver_profiles_application_ref on public.driver_profiles(application_ref)
  where application_ref is not null;
select pg_temp.add_check('public.driver_profiles', 'dp_application_ref_format', $c$check (application_ref is null or application_ref ~ '^AGL-[0-9]{4}-[23456789ABCDEFGHJKMNPQRSTVWXYZ]{8}$')$c$);

-- ── 8. updated_at triggers (function from 0011) ────────────────────────────
drop trigger if exists trg_lpa_touch on public.logistics_partner_applications;
create trigger trg_lpa_touch before update on public.logistics_partner_applications
  for each row execute function public.driver_network_touch_updated_at();
drop trigger if exists trg_tc_touch on public.transport_companies;
create trigger trg_tc_touch before update on public.transport_companies
  for each row execute function public.driver_network_touch_updated_at();

-- ── 9. RLS (default deny) ─────────────────────────────────────────────────
-- Fixes 0009: inside `exists (select 1 from company_users cu where cu.company_id = company_id ...)`
-- the unqualified `company_id` / `id` resolved to cu's own columns, so the check was always true
-- and any company member could read every company's fleet and drivers. Policies below qualify
-- every column, and grant SELECT only (no client writes).
alter table public.logistics_partner_applications enable row level security;
alter table public.transport_companies            enable row level security;
alter table public.company_users                  enable row level security;
alter table public.company_fleet_vehicles         enable row level security;
alter table public.company_drivers                enable row level security;
alter table public.individual_driver_vehicles     enable row level security;
alter table public.logistics_admin_actions        enable row level security;
alter table public.logistics_company_documents    enable row level security;

revoke all on public.logistics_partner_applications, public.transport_companies, public.company_users,
              public.company_fleet_vehicles, public.company_drivers, public.individual_driver_vehicles,
              public.logistics_admin_actions, public.logistics_company_documents
  from anon, authenticated;

drop policy if exists company_owner_select on public.transport_companies;
drop policy if exists company_vehicles_tenant_isolation on public.company_fleet_vehicles;
drop policy if exists company_drivers_tenant_isolation on public.company_drivers;

drop policy if exists lpa_owner_or_staff_select on public.logistics_partner_applications;
create policy lpa_owner_or_staff_select on public.logistics_partner_applications for select to authenticated
  using (logistics_partner_applications.user_id = (select auth.uid())::text or public.is_driver_staff());

drop policy if exists tc_owner_or_staff_select on public.transport_companies;
create policy tc_owner_or_staff_select on public.transport_companies for select to authenticated
  using (transport_companies.owner_user_id = (select auth.uid())::text
         or exists (select 1 from public.company_users cu
                    where cu.company_id = transport_companies.id
                      and cu.user_id = (select auth.uid())::text and cu.is_active)
         or public.is_driver_staff());

drop policy if exists cu_own_select on public.company_users;
create policy cu_own_select on public.company_users for select to authenticated
  using (company_users.user_id = (select auth.uid())::text or public.is_driver_staff());

drop policy if exists cfv_owner_or_staff_select on public.company_fleet_vehicles;
create policy cfv_owner_or_staff_select on public.company_fleet_vehicles for select to authenticated
  using (exists (select 1 from public.transport_companies tc
                 where tc.id = company_fleet_vehicles.company_id
                   and tc.owner_user_id = (select auth.uid())::text)
         or public.is_driver_staff());

drop policy if exists cd_owner_or_staff_select on public.company_drivers;
create policy cd_owner_or_staff_select on public.company_drivers for select to authenticated
  using (exists (select 1 from public.transport_companies tc
                 where tc.id = company_drivers.company_id
                   and tc.owner_user_id = (select auth.uid())::text)
         or public.is_driver_staff());

drop policy if exists lcd_owner_or_staff_select on public.logistics_company_documents;
create policy lcd_owner_or_staff_select on public.logistics_company_documents for select to authenticated
  using (exists (select 1 from public.logistics_partner_applications a
                 where a.id = logistics_company_documents.application_pk
                   and a.user_id = (select auth.uid())::text)
         or public.is_driver_staff());

-- individual_driver_vehicles and logistics_admin_actions: no policies = deny for API roles.

-- Column-level grants: admin-only columns (internal notes, risk flags, reviewer ids, PAN
-- fingerprint) are never readable through the API roles. (A column REVOKE cannot narrow a
-- table-wide GRANT in Postgres, so grant the allowed columns explicitly.)
grant select on public.company_users, public.company_fleet_vehicles, public.company_drivers to authenticated;
grant select (id, application_id, partner_type, user_id, status, rejection_reason, reviewed_at, full_name,
              mobile_number, email, state, district, taluk, village, pincode, declaration_accepted, current_step,
              submitted_at, consent_version, consent_at, language, created_at, updated_at)
  on public.logistics_partner_applications to authenticated;
grant select (id, application_id, application_pk, owner_user_id, company_name, trade_name, business_type,
              year_established, owner_name, owner_designation, mobile, owner_email, owner_phone_verified_at,
              owner_id_last4, email, gstin, pan_masked, state, district, taluk, address, pincode, operating_states,
              years_in_agri_transport, goods_types, office_phone, whatsapp_phone, contact_email,
              support_contact_name, support_contact_phone, website, total_vehicles_declared, vehicle_type_counts,
              refrigerated_count, service_districts, accepts_interstate, fleet_insurance_details, payout_upi_id,
              payout_ifsc, payout_account_last4, payout_account_holder, verification_status, rejection_reason,
              is_active, fleet_count, driver_count, created_at, updated_at)
  on public.transport_companies to authenticated;
grant select (id, application_pk, owner_kind, owner_id, doc_type, side, content_type, size_bytes, masked_number,
              expiry_date, status, rejection_reason, verified_at, superseded_at, created_at)
  on public.logistics_company_documents to authenticated;
