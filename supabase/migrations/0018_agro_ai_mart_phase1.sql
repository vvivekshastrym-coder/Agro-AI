-- 0018_agro_ai_mart_phase1.sql — Agro AI Mart PHASE 1 (sellers, categories, products, photos, approvals).
-- NO cart / checkout / payments. Mirrors backend/app/database/models.py (Mart Phase 1 section).
-- Idempotent. NOT applied automatically — apply manually after review (see docs/AGRO_AI_MART.md).
--
-- Security model: the FastAPI backend (table owner / service role) is the only reader and writer.
-- Every table below has RLS enabled with NO policies for anon/authenticated and all privileges revoked,
-- so the Supabase REST API (publishable key) can neither read nor write Mart data directly.
-- Money is integer paise. History / approval / audit tables are insert-only (trigger below).

-- ── 1. Categories: the produce Mart already owns mart_categories → extend additively ─────────────
create table if not exists public.mart_categories (
  id          text primary key,
  slug        varchar(50) not null unique,
  name_en     varchar(100) not null,
  name_hi     varchar(100) not null default '',
  name_kn     varchar(100) not null default '',
  icon        varchar(20) not null default '🥬',
  sort_order  integer not null default 0,
  is_active   boolean not null default true
);
alter table public.mart_categories
  add column if not exists parent_id            text references public.mart_categories(id) on delete set null,
  add column if not exists local_names          jsonb,
  add column if not exists description          text,
  add column if not exists regulated            boolean not null default false,
  add column if not exists publishing_enabled   boolean not null default true,
  add column if not exists allowed_seller_types jsonb,
  add column if not exists field_set            varchar(30) not null default 'common',
  add column if not exists required_fields      jsonb,
  add column if not exists required_documents   jsonb,
  add column if not exists stale_stock_hours    integer,
  add column if not exists returns_allowed      boolean,
  add column if not exists return_window_hours  integer,
  add column if not exists is_test              boolean not null default false,
  add column if not exists created_at           timestamptz default now(),
  add column if not exists updated_at           timestamptz;
do $$ begin
  alter table public.mart_categories add constraint chk_mart_categories_field_set
    check (field_set in ('common', 'fertiliser', 'fresh_produce'));
exception when duplicate_object then null; end $$;
create index if not exists ix_mart_categories_parent on public.mart_categories(parent_id);

-- Default category tree (structure only, no products). Regulated categories start BLOCKED.
insert into public.mart_categories (id, slug, name_en, icon, sort_order, is_active, regulated, publishing_enabled,
                                    allowed_seller_types, field_set, required_fields, required_documents, local_names,
                                    stale_stock_hours, returns_allowed, return_window_hours)
values
  ('mcat_fertilisers', 'fertilisers', 'Fertilisers', '🧪', 10, true, true, false, '["general","fertilizer_only"]', 'fertiliser', '[]', '["fertilizer_licence"]', '{}', null, null, null),
  ('mcat_seeds', 'seeds', 'Seeds', '🌱', 20, true, true, false, '["general"]', 'common', '[]', '["seed_licence"]', '{}', null, null, null),
  ('mcat_crop_protection', 'crop-protection', 'Crop Protection (Pesticides)', '🛡️', 30, true, true, false, '["general"]', 'common', '[]', '["pesticide_licence"]', '{}', null, null, null),
  ('mcat_farm_tools', 'farm-tools', 'Farm Tools & Equipment', '🧰', 40, true, false, true, '["general"]', 'common', '[]', '[]', '{}', null, null, null),
  ('mcat_irrigation', 'irrigation', 'Irrigation', '💧', 50, true, false, true, '["general"]', 'common', '[]', '[]', '{}', null, null, null),
  ('mcat_fresh_produce', 'fresh-produce', 'Fresh Produce', '🥬', 60, true, false, true, '["general"]', 'fresh_produce', '[]', '[]', '{}', 24, false, 0)
on conflict (slug) do nothing;

-- ── 2. Counters & settings ──────────────────────────────────────────────────────────────────────
create table if not exists public.mart_id_counters (
  prefix      varchar(20) primary key,
  last_value  integer not null default 0
);
create table if not exists public.mart_settings (
  key         varchar(60) primary key,
  value       jsonb,
  updated_by  text,
  updated_at  timestamptz not null default now()
);

-- ── 3. Sellers (approval #1) ────────────────────────────────────────────────────────────────────
create table if not exists public.mart_sellers (
  id                 text primary key default gen_random_uuid()::text,
  seller_code        varchar(20) not null unique,
  seller_type        varchar(20) not null check (seller_type in ('general', 'fertilizer_only')),
  user_id            text not null unique references public.users(id) on delete cascade,
  status             varchar(20) not null default 'draft'
                     check (status in ('draft','submitted','under_review','needs_info','approved','rejected','suspended')),
  status_reason      text,
  legal_name         varchar(150) not null,
  business_name      varchar(150) not null,
  contact_name       varchar(120) not null,
  mobile_e164        varchar(16) not null unique,
  mobile_verified    boolean not null default false,
  email              varchar(255),
  address_line       varchar(255) not null,
  village_city       varchar(120) not null,
  district           varchar(80) not null,
  state              varchar(80) not null,
  pincode            varchar(6) not null check (pincode ~ '^[1-9][0-9]{5}$'),
  gstin              varchar(15) unique,
  pan_hash           varchar(64) unique,          -- HMAC only; raw PAN is never stored
  pan_last4          varchar(4),
  upi_hash           varchar(64) unique,          -- HMAC only; raw UPI ID is never stored
  upi_masked         varchar(80),
  bank_account_last4 varchar(4),                  -- last 4 only
  bank_ifsc          varchar(11),
  bank_holder_name   varchar(120),
  declarations       jsonb,
  submitted_at       timestamptz,
  reviewed_by        text,
  reviewed_at        timestamptz,
  is_test            boolean not null default false,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  constraint chk_mart_sellers_code check (
    (seller_type = 'general' and seller_code ~ '^AGRO-GEN-[0-9]{5,}$') or
    (seller_type = 'fertilizer_only' and seller_code ~ '^AGRO-FERT-[0-9]{5,}$'))
);
create index if not exists ix_mart_sellers_status on public.mart_sellers(status);
create index if not exists ix_mart_sellers_pincode on public.mart_sellers(pincode);

create table if not exists public.mart_seller_status_history (
  id           text primary key default gen_random_uuid()::text,
  seller_id    text not null references public.mart_sellers(id) on delete cascade,
  from_status  varchar(20),
  to_status    varchar(20) not null,
  reason       text,
  actor_id     text,
  actor_type   varchar(20) not null,
  created_at   timestamptz not null default now()
);
create index if not exists ix_mart_seller_status_history_seller on public.mart_seller_status_history(seller_id);

create table if not exists public.mart_seller_documents (
  id            text primary key default gen_random_uuid()::text,
  seller_id     text not null references public.mart_sellers(id) on delete cascade,
  doc_type      varchar(40) not null,
  storage_key   varchar(300) not null,
  content_type  varchar(50) not null,
  size_bytes    integer not null check (size_bytes between 1 and 5242880),
  sha256        varchar(64) not null,
  status        varchar(20) not null default 'pending' check (status in ('pending','verified','rejected')),
  reject_reason text,
  reviewed_by   text,
  reviewed_at   timestamptz,
  uploaded_at   timestamptz not null default now()
);
create index if not exists ix_mart_seller_documents_seller on public.mart_seller_documents(seller_id);

create table if not exists public.mart_seller_licences (
  id              text primary key default gen_random_uuid()::text,
  seller_id       text not null references public.mart_sellers(id) on delete cascade,
  licence_type    varchar(40) not null,
  licence_number  varchar(60) not null,
  valid_until     varchar(10),
  document_id     text references public.mart_seller_documents(id) on delete set null,
  status          varchar(20) not null default 'pending' check (status in ('pending','verified','rejected')),
  reviewed_by     text,
  reviewed_at     timestamptz,
  created_at      timestamptz not null default now(),
  constraint uq_mart_licence_type_number unique (licence_type, licence_number)
);
create index if not exists ix_mart_seller_licences_seller on public.mart_seller_licences(seller_id);

-- ── 4. Seller-category permissions (approval #2) ────────────────────────────────────────────────
create table if not exists public.mart_seller_categories (
  id            text primary key default gen_random_uuid()::text,
  seller_id     text not null references public.mart_sellers(id) on delete cascade,
  category_id   text not null references public.mart_categories(id) on delete cascade,
  status        varchar(20) not null default 'requested' check (status in ('requested','approved','rejected','revoked')),
  reason        text,
  requested_at  timestamptz not null default now(),
  decided_by    text,
  decided_at    timestamptz,
  constraint uq_mart_seller_category unique (seller_id, category_id)
);
create index if not exists ix_mart_seller_categories_status on public.mart_seller_categories(status);

create table if not exists public.mart_seller_category_history (
  id                  text primary key default gen_random_uuid()::text,
  seller_category_id  text not null references public.mart_seller_categories(id) on delete cascade,
  from_status         varchar(20),
  to_status           varchar(20) not null,
  reason              text,
  actor_id            text,
  actor_type          varchar(20) not null,
  created_at          timestamptz not null default now()
);

-- ── 5. Products (approval #3) ───────────────────────────────────────────────────────────────────
create table if not exists public.mart_products (
  id                text primary key default gen_random_uuid()::text,
  product_code      varchar(20) not null unique check (product_code ~ '^AGRO-P-[0-9]{6,}$'),
  seller_id         text not null references public.mart_sellers(id) on delete cascade,
  category_id       text not null references public.mart_categories(id),
  source            varchar(10) not null check (source in ('seller','admin')),
  created_by        text not null,
  name              varchar(150) not null,
  brand             varchar(100),
  description       text,
  unit              varchar(20) not null,
  pack_size         varchar(40),
  attributes        jsonb,
  claims            jsonb,
  claims_verified   boolean not null default false,
  price_paise       integer not null check (price_paise > 0),
  mrp_paise         integer check (mrp_paise is null or mrp_paise > 0),
  mrp_verified      boolean not null default false,
  price_updated_at  timestamptz default now(),
  stock_qty         integer not null default 0 check (stock_qty >= 0),
  stock_updated_at  timestamptz default now(),
  min_order_qty     integer not null default 1 check (min_order_qty >= 1),
  service_pincodes  jsonb,
  status            varchar(20) not null default 'draft'
                    check (status in ('draft','submitted','under_review','needs_changes','approved','rejected','suspended','archived')),
  is_active         boolean not null default true,
  photo_exception   boolean not null default false,
  review_reason     text,
  approved_by       text,
  approved_at       timestamptz,
  submitted_at      timestamptz,
  version           integer not null default 1,
  is_test           boolean not null default false,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint chk_mart_products_price_vs_mrp check (mrp_paise is null or price_paise <= mrp_paise)
);
create index if not exists ix_mart_products_visible on public.mart_products(status, is_active, category_id);
create index if not exists ix_mart_products_seller on public.mart_products(seller_id);

create table if not exists public.mart_product_approvals (
  id               text primary key default gen_random_uuid()::text,
  product_id       text not null references public.mart_products(id) on delete cascade,
  product_version  integer not null,
  from_status      varchar(20),
  to_status        varchar(20) not null,
  decision         varchar(30) not null,
  checklist        jsonb,
  reason           text,
  actor_id         text,
  actor_type       varchar(20) not null,
  actor_role       varchar(30),
  created_at       timestamptz not null default now()
);
create index if not exists ix_mart_product_approvals_product on public.mart_product_approvals(product_id);

create table if not exists public.mart_product_photos (
  id             text primary key default gen_random_uuid()::text,
  product_id     text not null references public.mart_products(id) on delete cascade,
  seller_id      text not null references public.mart_sellers(id) on delete cascade,
  position       integer not null default 0,
  is_primary     boolean not null default false,
  status         varchar(20) not null default 'pending' check (status in ('pending','approved','rejected')),
  private_key    varchar(300) not null,
  public_key     varchar(300),
  webp_key       varchar(300),
  content_type   varchar(30) not null check (content_type in ('image/jpeg','image/png','image/webp')),
  size_bytes     integer not null check (size_bytes between 1 and 5242880),
  width          integer,
  height         integer,
  sha256         varchar(64) not null,
  uploaded_by    text not null,
  reject_reason  text,
  reviewed_by    text,
  reviewed_at    timestamptz,
  created_at     timestamptz not null default now()
);
create index if not exists ix_mart_product_photos_product on public.mart_product_photos(product_id);
create unique index if not exists uq_mart_product_one_primary on public.mart_product_photos(product_id) where is_primary;

create table if not exists public.mart_price_history (
  id               text primary key default gen_random_uuid()::text,
  product_id       text not null references public.mart_products(id) on delete cascade,
  old_price_paise  integer,
  new_price_paise  integer not null,
  old_mrp_paise    integer,
  new_mrp_paise    integer,
  actor_id         text,
  actor_type       varchar(20) not null,
  reason           varchar(200),
  created_at       timestamptz not null default now()
);
create index if not exists ix_mart_price_history_product on public.mart_price_history(product_id);

create table if not exists public.mart_inventory_history (
  id          text primary key default gen_random_uuid()::text,
  product_id  text not null references public.mart_products(id) on delete cascade,
  old_qty     integer,
  new_qty     integer not null,
  actor_id    text,
  actor_type  varchar(20) not null,
  reason      varchar(200),
  created_at  timestamptz not null default now()
);
create index if not exists ix_mart_inventory_history_product on public.mart_inventory_history(product_id);

create table if not exists public.mart_audit_log (
  id          text primary key default gen_random_uuid()::text,
  actor_id    text,
  actor_type  varchar(20) not null,
  actor_role  varchar(30),
  action      varchar(80) not null,
  entity      varchar(40) not null,
  entity_id   varchar(64),
  details     jsonb,
  ip_address  varchar(50),
  created_at  timestamptz not null default now()
);
create index if not exists ix_mart_audit_log_entity on public.mart_audit_log(entity, entity_id);
create index if not exists ix_mart_audit_log_created on public.mart_audit_log(created_at);

-- ── 6. Guards (defence in depth — the backend enforces the same rules) ──────────────────────────
-- 6a. Insert-only history/approval/audit tables. Deleting test rows requires an explicit session flag:
--     set local agro.mart_test_cleanup = 'on';  (only rows of is_test sellers should ever be removed)
create or replace function public.mart_insert_only() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if tg_op = 'DELETE' and coalesce(current_setting('agro.mart_test_cleanup', true), '') = 'on' then
    return old;
  end if;
  raise exception '% is insert-only', tg_table_name using errcode = '42501';
end $$;
do $$
declare t text;
begin
  foreach t in array array['mart_seller_status_history','mart_seller_category_history','mart_product_approvals',
                           'mart_price_history','mart_inventory_history','mart_audit_log'] loop
    execute format('drop trigger if exists trg_%1$s_insert_only on public.%1$s', t);
    execute format('create trigger trg_%1$s_insert_only before update or delete on public.%1$s
                    for each row execute function public.mart_insert_only()', t);
  end loop;
end $$;

-- 6b. Server-generated identity of a seller never changes.
create or replace function public.mart_sellers_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if new.seller_code <> old.seller_code or new.seller_type <> old.seller_type or new.user_id <> old.user_id then
    raise exception 'seller_code, seller_type and user_id are immutable' using errcode = '42501';
  end if;
  new.updated_at := now();
  return new;
end $$;
drop trigger if exists trg_mart_sellers_guard on public.mart_sellers;
create trigger trg_mart_sellers_guard before update on public.mart_sellers
  for each row execute function public.mart_sellers_guard();

-- 6c. Category permission is required in the DB too: a product can only MOVE INTO submitted/under_review/
--     approved for an approved seller holding an APPROVED permission for that category, and only into
--     approved while the category is active with publishing enabled. (Later suspensions/revocations hide
--     products at read time in the backend; they don't block unrelated edits like stock updates.)
create or replace function public.mart_products_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
declare changed boolean := (tg_op = 'INSERT' or new.status is distinct from old.status
                            or new.category_id is distinct from old.category_id);
begin
  if changed and new.status in ('submitted', 'under_review', 'approved') then
    if not exists (select 1 from public.mart_sellers s where s.id = new.seller_id and s.status = 'approved') then
      raise exception 'seller is not approved' using errcode = '42501';
    end if;
    if not exists (select 1 from public.mart_seller_categories sc where sc.seller_id = new.seller_id
                   and sc.category_id = new.category_id and sc.status = 'approved') then
      raise exception 'seller has no approved permission for this category' using errcode = '42501';
    end if;
  end if;
  if changed and new.status = 'approved' and not exists (select 1 from public.mart_categories c where c.id = new.category_id
                                             and c.is_active and c.publishing_enabled) then
    raise exception 'category publishing is disabled' using errcode = '42501';
  end if;
  if tg_op = 'UPDATE' then
    if new.product_code <> old.product_code or new.seller_id <> old.seller_id or new.source <> old.source
       or new.created_by <> old.created_by then
      raise exception 'product_code, seller_id, source and created_by are immutable' using errcode = '42501';
    end if;
    new.updated_at := now();
  end if;
  return new;
end $$;
drop trigger if exists trg_mart_products_guard on public.mart_products;
create trigger trg_mart_products_guard before insert or update on public.mart_products
  for each row execute function public.mart_products_guard();

-- 6d. Maker-checker: nobody approves/reinstates a product they created or that belongs to their own seller account.
create or replace function public.mart_product_approvals_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if new.decision in ('approve', 'reinstate') and new.actor_type = 'admin' then
    if exists (select 1 from public.mart_products p join public.mart_sellers s on s.id = p.seller_id
               where p.id = new.product_id and (p.created_by = new.actor_id or s.user_id = new.actor_id)) then
      raise exception 'maker-checker: creator/owner cannot approve' using errcode = '42501';
    end if;
  end if;
  if new.decision in ('approve', 'reinstate') and new.actor_type <> 'admin' then
    raise exception 'only admins can approve products' using errcode = '42501';
  end if;
  return new;
end $$;
drop trigger if exists trg_mart_product_approvals_guard on public.mart_product_approvals;
create trigger trg_mart_product_approvals_guard before insert on public.mart_product_approvals
  for each row execute function public.mart_product_approvals_guard();

-- ── 7. Lock the REST API out (backend-only tables) ──────────────────────────────────────────────
do $$
declare t text;
begin
  foreach t in array array['mart_id_counters','mart_settings','mart_sellers','mart_seller_status_history',
                           'mart_seller_documents','mart_seller_licences','mart_seller_categories',
                           'mart_seller_category_history','mart_products','mart_product_approvals',
                           'mart_product_photos','mart_price_history','mart_inventory_history','mart_audit_log'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
  end loop;
end $$;
-- mart_categories is shared with the produce Mart; it holds no personal data. Make sure RLS is on and the
-- API roles can at most read it (the backend serves categories anyway).
alter table public.mart_categories enable row level security;
revoke insert, update, delete, truncate on public.mart_categories from anon, authenticated;

-- ── 8. Private media bucket (documents + product photos). Customers never get bucket URLs:
--       approved photos are streamed by /api/mart/v1/media/{id}, which re-checks visibility each time.
do $$
begin
  if to_regclass('storage.buckets') is not null then
    insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
    values ('mart-media', 'mart-media', false, 5242880,
            array['image/jpeg', 'image/png', 'image/webp', 'application/pdf'])
    on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
                                   allowed_mime_types = excluded.allowed_mime_types;
  end if;
  -- No storage.objects policies for anon/authenticated: only the backend (service key) reads or writes.
end $$;
