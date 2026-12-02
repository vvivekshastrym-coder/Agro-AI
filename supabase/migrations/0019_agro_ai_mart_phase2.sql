-- 0019_agro_ai_mart_phase2.sql — Agro AI Mart PHASE 2 (cart, checkout, orders, payments, delivery, returns, support).
-- Requires 0018. Mirrors backend/app/database/models.py (Mart Phase 2 section).
-- Idempotent. NOT applied automatically — apply manually after review (see docs/AGRO_AI_MART.md §Phase 2).
--
-- Same security model as 0018: the FastAPI backend is the only reader/writer; RLS on, no policies, privileges
-- revoked from anon/authenticated. Money is integer paise. Order events, support messages are insert-only;
-- webhook events are immutable except a one-time `result`. These are NEW tables: the produce Mart's
-- mart_orders / mart_order_items are not touched.

-- ── 1. Additive columns ─────────────────────────────────────────────────────────────────────────
alter table public.mart_categories add column if not exists gst_rate_bps integer
  check (gst_rate_bps is null or gst_rate_bps in (0, 25, 300, 500, 1200, 1800, 2800));
alter table public.mart_categories add column if not exists hsn_code varchar(10);
alter table public.mart_categories add column if not exists commission_bps integer
  check (commission_bps is null or commission_bps between 0 and 5000);
alter table public.mart_sellers add column if not exists gateway_linked_account_id varchar(64);

-- ── 2. Serviceability, addresses, carts ─────────────────────────────────────────────────────────
create table if not exists public.mart_serviceable_pincodes (
  pincode            varchar(6) primary key check (pincode ~ '^[1-9][0-9]{5}$'),
  is_active          boolean not null default true,
  pod_enabled        boolean not null default false,
  delivery_fee_paise integer not null default 0 check (delivery_fee_paise >= 0),
  eta_days           integer check (eta_days between 1 and 30),
  updated_by         text,
  updated_at         timestamptz default now()
);

create table if not exists public.mart_addresses (
  id          text primary key default gen_random_uuid()::text,
  user_id     text not null references public.users(id) on delete cascade,
  name        varchar(120) not null,
  phone_e164  varchar(16) not null,
  line1       varchar(200) not null,
  line2       varchar(200),
  landmark    varchar(120),
  city        varchar(120) not null,
  district    varchar(80) not null,
  state       varchar(80) not null,
  pincode     varchar(6) not null check (pincode ~ '^[1-9][0-9]{5}$'),
  created_at  timestamptz default now()
);
create index if not exists ix_mart_addresses_user on public.mart_addresses(user_id);

create table if not exists public.mart_carts (
  id         text primary key default gen_random_uuid()::text,
  user_id    text not null unique references public.users(id) on delete cascade,
  updated_at timestamptz default now()
);

create table if not exists public.mart_cart_items (
  id               text primary key default gen_random_uuid()::text,
  cart_id          text not null references public.mart_carts(id) on delete cascade,
  product_id       text not null references public.mart_products(id) on delete cascade,
  qty              integer not null check (qty > 0),
  price_seen_paise integer not null check (price_seen_paise > 0),
  added_at         timestamptz default now(),
  constraint uq_mart_cart_product unique (cart_id, product_id)
);
create index if not exists ix_mart_cart_items_cart on public.mart_cart_items(cart_id);

-- ── 3. Orders ───────────────────────────────────────────────────────────────────────────────────
create table if not exists public.mart_customer_orders (
  id                     text primary key default gen_random_uuid()::text,
  order_number           varchar(20) not null unique,
  customer_id            text not null references public.users(id) on delete cascade,
  seller_id              text not null references public.mart_sellers(id),
  status                 varchar(20) not null default 'pending_payment',
  payment_method         varchar(10) not null,
  payment_status         varchar(20) not null default 'pending',
  address                jsonb not null,
  delivery_pincode       varchar(6) not null,
  items_total_paise      integer not null,
  delivery_fee_paise     integer not null default 0 check (delivery_fee_paise >= 0),
  total_paise            integer not null,
  gst_total_paise        integer not null default 0 check (gst_total_paise >= 0),
  commission_bps         integer not null default 0,
  commission_paise       integer not null default 0,
  seller_payout_paise    integer not null,
  currency               varchar(3) not null default 'INR',
  idempotency_key        varchar(80),
  reservation_expires_at timestamptz,
  cancel_reason          text,
  cancelled_by           varchar(20),
  return_reason          text,
  return_requested_at    timestamptz,
  delivered_at           timestamptz,
  is_test                boolean not null default false,
  created_at             timestamptz default now(),
  updated_at             timestamptz default now(),
  constraint chk_mart_co_status check (status in ('pending_payment','confirmed','accepted','packed','shipped','delivered',
                                                  'cancelled','expired','return_requested','returned')),
  constraint chk_mart_co_method check (payment_method in ('online','pod')),
  constraint chk_mart_co_amounts check (total_paise > 0 and items_total_paise > 0 and commission_paise >= 0
                                        and total_paise = items_total_paise + delivery_fee_paise
                                        and seller_payout_paise = total_paise - commission_paise)
);
create index if not exists ix_mart_co_customer on public.mart_customer_orders(customer_id, created_at desc);
create index if not exists ix_mart_co_seller on public.mart_customer_orders(seller_id, created_at desc);
create index if not exists ix_mart_co_status on public.mart_customer_orders(status);

create table if not exists public.mart_customer_order_items (
  id                  text primary key default gen_random_uuid()::text,
  order_id            text not null references public.mart_customer_orders(id) on delete cascade,
  product_id          text not null references public.mart_products(id),
  product_code        varchar(20) not null,
  category_id         text not null,
  name                varchar(150) not null,
  brand               varchar(100),
  unit                varchar(20) not null,
  pack_size           varchar(40),
  qty                 integer not null check (qty > 0),
  unit_price_paise    integer not null check (unit_price_paise > 0),
  mrp_paise           integer,
  line_total_paise    integer not null,
  gst_rate_bps        integer not null default 0,
  hsn_code            varchar(10),
  taxable_paise       integer not null,
  tax_paise           integer not null default 0,
  returns_allowed     boolean not null default false,
  return_window_hours integer not null default 0,
  constraint chk_mart_coi_total check (line_total_paise = unit_price_paise * qty and taxable_paise + tax_paise = line_total_paise)
);
create index if not exists ix_mart_coi_order on public.mart_customer_order_items(order_id);

create table if not exists public.mart_stock_reservations (
  id          text primary key default gen_random_uuid()::text,
  order_id    text not null references public.mart_customer_orders(id) on delete cascade,
  product_id  text not null references public.mart_products(id),
  qty         integer not null check (qty > 0),
  status      varchar(12) not null default 'held' check (status in ('held','committed','released')),
  expires_at  timestamptz,
  released_at timestamptz,
  created_at  timestamptz default now()
);
create index if not exists ix_mart_res_order on public.mart_stock_reservations(order_id);
create index if not exists ix_mart_res_held on public.mart_stock_reservations(expires_at) where status = 'held';

create table if not exists public.mart_order_events (
  id          text primary key default gen_random_uuid()::text,
  order_id    text not null references public.mart_customer_orders(id) on delete cascade,
  from_status varchar(20),
  to_status   varchar(20) not null,
  actor_id    text,
  actor_type  varchar(20) not null,
  reason      text,
  created_at  timestamptz default now()
);
create index if not exists ix_mart_order_events_order on public.mart_order_events(order_id);

create table if not exists public.mart_idempotency_keys (
  id           text primary key default gen_random_uuid()::text,
  user_id      text not null,
  key          varchar(80) not null,
  request_hash varchar(64) not null,
  status_code  integer,
  response     jsonb,
  created_at   timestamptz default now(),
  constraint uq_mart_idem_user_key unique (user_id, key)
);

-- ── 4. Payments, webhooks, refunds ──────────────────────────────────────────────────────────────
create table if not exists public.mart_payments (
  id                 text primary key default gen_random_uuid()::text,
  order_id           text not null references public.mart_customer_orders(id) on delete cascade,
  provider           varchar(20) not null,
  gateway_order_id   varchar(64) unique,
  gateway_payment_id varchar(64) unique,
  amount_paise       integer not null check (amount_paise > 0),
  currency           varchar(3) not null default 'INR',
  status             varchar(20) not null default 'created' check (status in ('created','captured','failed','amount_mismatch')),
  failure_reason     varchar(300),
  transfers          jsonb,
  refunded_paise     integer not null default 0 check (refunded_paise >= 0 and refunded_paise <= amount_paise),
  created_at         timestamptz default now(),
  updated_at         timestamptz default now()
);
create index if not exists ix_mart_payments_order on public.mart_payments(order_id);

create table if not exists public.mart_payment_events (
  id             text primary key default gen_random_uuid()::text,
  provider       varchar(20) not null,
  event_id       varchar(100) not null unique,
  event_type     varchar(60) not null,
  payload_sha256 varchar(64) not null,
  result         varchar(200),
  created_at     timestamptz default now()
);

create table if not exists public.mart_refunds (
  id                text primary key default gen_random_uuid()::text,
  order_id          text not null references public.mart_customer_orders(id) on delete cascade,
  payment_id        text references public.mart_payments(id),
  amount_paise      integer not null check (amount_paise > 0),
  reason            varchar(300),
  status            varchar(20) not null default 'pending'
                    check (status in ('pending','processed','failed','manual_pending','manual_done')),
  gateway_refund_id varchar(64) unique,
  reference         varchar(120),
  initiated_by      text,
  created_at        timestamptz default now(),
  updated_at        timestamptz default now()
);
create index if not exists ix_mart_refunds_order on public.mart_refunds(order_id);

-- ── 5. Delivery, invoices, support ──────────────────────────────────────────────────────────────
create table if not exists public.mart_deliveries (
  id                  text primary key default gen_random_uuid()::text,
  order_id            text not null unique references public.mart_customer_orders(id) on delete cascade,
  status              varchar(20) not null default 'pending',
  courier             varchar(80),
  tracking_number     varchar(80),
  shipped_at          timestamptz,
  delivered_at        timestamptz,
  cod_collected_paise integer,
  updated_by          text,
  updated_at          timestamptz default now()
);

create table if not exists public.mart_invoices (
  id             text primary key default gen_random_uuid()::text,
  order_id       text not null unique references public.mart_customer_orders(id) on delete cascade,
  invoice_number varchar(40) not null unique,
  kind           varchar(20) not null check (kind in ('tax_invoice','bill_of_supply')),
  supply_type    varchar(10) not null check (supply_type in ('intra','inter')),
  seller         jsonb not null,
  buyer          jsonb not null,
  platform       jsonb,
  lines          jsonb not null,
  totals         jsonb not null,
  issued_at      timestamptz default now()
);

create table if not exists public.mart_support_tickets (
  id            text primary key default gen_random_uuid()::text,
  ticket_number varchar(20) not null unique,
  user_id       text not null references public.users(id) on delete cascade,
  order_id      text references public.mart_customer_orders(id) on delete set null,
  topic         varchar(20) not null check (topic in ('order','payment','return','product','other')),
  subject       varchar(150) not null,
  status        varchar(20) not null default 'open' check (status in ('open','awaiting_customer','resolved','closed')),
  created_at    timestamptz default now(),
  updated_at    timestamptz default now()
);
create index if not exists ix_mart_tickets_user on public.mart_support_tickets(user_id);

create table if not exists public.mart_support_messages (
  id          text primary key default gen_random_uuid()::text,
  ticket_id   text not null references public.mart_support_tickets(id) on delete cascade,
  author_id   text,
  author_type varchar(20) not null check (author_type in ('customer','admin')),
  body        text not null,
  created_at  timestamptz default now()
);
create index if not exists ix_mart_support_messages_ticket on public.mart_support_messages(ticket_id);

-- ── 6. Guards ───────────────────────────────────────────────────────────────────────────────────
-- 6a. Insert-only (reuses public.mart_insert_only() from 0018; test cleanup needs agro.mart_test_cleanup='on').
do $$
declare t text;
begin
  foreach t in array array['mart_order_events','mart_support_messages'] loop
    execute format('drop trigger if exists trg_%1$s_insert_only on public.%1$s', t);
    execute format('create trigger trg_%1$s_insert_only before update or delete on public.%1$s
                    for each row execute function public.mart_insert_only()', t);
  end loop;
end $$;

-- 6b. Webhook log: immutable except `result`, which may be set once.
create or replace function public.mart_payment_events_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if tg_op = 'DELETE' then
    if coalesce(current_setting('agro.mart_test_cleanup', true), '') = 'on' then return old; end if;
    raise exception 'mart_payment_events is insert-only' using errcode = '42501';
  end if;
  if new.event_id is distinct from old.event_id or new.event_type is distinct from old.event_type
     or new.payload_sha256 is distinct from old.payload_sha256 or new.provider is distinct from old.provider
     or old.result is not null then
    raise exception 'mart_payment_events is immutable' using errcode = '42501';
  end if;
  return new;
end $$;
drop trigger if exists trg_mart_payment_events_guard on public.mart_payment_events;
create trigger trg_mart_payment_events_guard before update or delete on public.mart_payment_events
  for each row execute function public.mart_payment_events_guard();

-- 6c. Order money and identity never change after creation (status/payment/delivery fields may).
create or replace function public.mart_customer_orders_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if new.order_number is distinct from old.order_number or new.customer_id is distinct from old.customer_id
     or new.seller_id is distinct from old.seller_id or new.payment_method is distinct from old.payment_method
     or new.items_total_paise is distinct from old.items_total_paise or new.total_paise is distinct from old.total_paise
     or new.delivery_fee_paise is distinct from old.delivery_fee_paise or new.commission_paise is distinct from old.commission_paise
     or new.seller_payout_paise is distinct from old.seller_payout_paise or new.address is distinct from old.address then
    raise exception 'order amounts and identity are immutable' using errcode = '42501';
  end if;
  if old.status in ('cancelled','returned') and new.status is distinct from old.status then
    raise exception 'order % is final', old.order_number using errcode = '42501';
  end if;
  return new;
end $$;
drop trigger if exists trg_mart_customer_orders_guard on public.mart_customer_orders;
create trigger trg_mart_customer_orders_guard before update on public.mart_customer_orders
  for each row execute function public.mart_customer_orders_guard();

-- 6d. Order item snapshots are immutable.
create or replace function public.mart_order_items_guard() returns trigger
language plpgsql set search_path = public, pg_temp as $$
begin
  if tg_op = 'DELETE' and coalesce(current_setting('agro.mart_test_cleanup', true), '') = 'on' then return old; end if;
  raise exception 'order item snapshots are immutable' using errcode = '42501';
end $$;
drop trigger if exists trg_mart_order_items_guard on public.mart_customer_order_items;
create trigger trg_mart_order_items_guard before update or delete on public.mart_customer_order_items
  for each row execute function public.mart_order_items_guard();

-- ── 7. Lock the REST API out ────────────────────────────────────────────────────────────────────
do $$
declare t text;
begin
  foreach t in array array['mart_serviceable_pincodes','mart_addresses','mart_carts','mart_cart_items',
                           'mart_customer_orders','mart_customer_order_items','mart_stock_reservations',
                           'mart_order_events','mart_idempotency_keys','mart_payments','mart_payment_events',
                           'mart_refunds','mart_deliveries','mart_invoices','mart_support_tickets',
                           'mart_support_messages'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon, authenticated', t);
  end loop;
end $$;

-- Nothing is seeded: no serviceable PIN codes, no commission, checkout stays OFF (mart_settings default).
