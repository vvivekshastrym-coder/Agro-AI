-- Agro AI — Manual Mandi Price Management Migration (0014)
-- Extends existing mandi_markets & mandi_prices; adds commodities/aliases, sync runs,
-- history, evidence, conflicts, freshness rules, data quality queue, and admin scope.
-- Enforces maker-checker, RLS, insert-only audit/history, and farmer verified-only views.

-- 1. Extend mandi_markets with taluk
ALTER TABLE IF EXISTS public.mandi_markets
  ADD COLUMN IF NOT EXISTS taluk VARCHAR(100);

-- 2. Canonical Commodities & Alias Table (no seed prices)
CREATE TABLE IF NOT EXISTS public.mandi_commodities (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  canonical_name VARCHAR(100) NOT NULL UNIQUE,
  category VARCHAR(60),
  default_unit VARCHAR(20) NOT NULL DEFAULT 'quintal',
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.mandi_commodity_aliases (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  commodity_id TEXT NOT NULL REFERENCES public.mandi_commodities(id) ON DELETE CASCADE,
  alias_name VARCHAR(100) NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Seed canonical commodity names & spelling aliases (zero prices)
INSERT INTO public.mandi_commodities (canonical_name, category) VALUES
  ('Tomato', 'Vegetables'),
  ('Onion', 'Vegetables'),
  ('Potato', 'Vegetables'),
  ('Paddy (Dhan)', 'Cereals'),
  ('Wheat', 'Cereals'),
  ('Maize', 'Cereals'),
  ('Ragi (Finger Millet)', 'Millets'),
  ('Cotton', 'Commercial'),
  ('Chilli (Red)', 'Spices'),
  ('Bengal Gram (Chana)', 'Pulses'),
  ('Green Gram (Moong)', 'Pulses'),
  ('Tur / Arhar (Red Gram)', 'Pulses'),
  ('Groundnut', 'Oilseeds'),
  ('Soybean', 'Oilseeds'),
  ('Mustard', 'Oilseeds'),
  ('Garlic', 'Spices'),
  ('Ginger', 'Spices'),
  ('Turmeric', 'Spices'),
  ('Banana', 'Fruits'),
  ('Mango', 'Fruits'),
  ('Arecanut', 'Plantation'),
  ('Copra / Coconut', 'Plantation')
ON CONFLICT (canonical_name) DO NOTHING;

INSERT INTO public.mandi_commodity_aliases (commodity_id, alias_name)
SELECT id, 'Paddy' FROM public.mandi_commodities WHERE canonical_name = 'Paddy (Dhan)'
ON CONFLICT (alias_name) DO NOTHING;
INSERT INTO public.mandi_commodity_aliases (commodity_id, alias_name)
SELECT id, 'Soyabean' FROM public.mandi_commodities WHERE canonical_name = 'Soybean'
ON CONFLICT (alias_name) DO NOTHING;
INSERT INTO public.mandi_commodity_aliases (commodity_id, alias_name)
SELECT id, 'Gram (Chana)' FROM public.mandi_commodities WHERE canonical_name = 'Bengal Gram (Chana)'
ON CONFLICT (alias_name) DO NOTHING;
INSERT INTO public.mandi_commodity_aliases (commodity_id, alias_name)
SELECT id, 'Chana' FROM public.mandi_commodities WHERE canonical_name = 'Bengal Gram (Chana)'
ON CONFLICT (alias_name) DO NOTHING;

-- 3. Sync Runs Tracking
CREATE TABLE IF NOT EXISTS public.mandi_sync_runs (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  provider_name VARCHAR(100) NOT NULL,
  status VARCHAR(30) NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed')),
  records_fetched INTEGER NOT NULL DEFAULT 0,
  records_saved INTEGER NOT NULL DEFAULT 0,
  latest_reporting_date DATE,
  error_message TEXT,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  completed_at TIMESTAMPTZ,
  triggered_by TEXT
);

-- 4. Extend mandi_prices for Manual + Auto Single Source of Truth
ALTER TABLE IF EXISTS public.mandi_prices
  ADD COLUMN IF NOT EXISTS market_id TEXT REFERENCES public.mandi_markets(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS commodity_id TEXT REFERENCES public.mandi_commodities(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS variety VARCHAR(100) NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS grade VARCHAR(60) NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS taluk VARCHAR(100),
  ADD COLUMN IF NOT EXISTS origin VARCHAR(40) NOT NULL DEFAULT 'official_feed'
    CHECK (origin IN (
      'official_feed', 'authorised_feed', 'verified_apmc_report',
      'admin_entered_with_evidence', 'admin_entered_unverified', 'third_party'
    )),
  ADD COLUMN IF NOT EXISTS origin_class VARCHAR(20) NOT NULL DEFAULT 'official'
    CHECK (origin_class IN ('official', 'manual', 'third_party')),
  ADD COLUMN IF NOT EXISTS source_priority INTEGER NOT NULL DEFAULT 1 CHECK (source_priority BETWEEN 1 AND 6),
  ADD COLUMN IF NOT EXISTS source_ref VARCHAR(500),
  ADD COLUMN IF NOT EXISTS source_record_id VARCHAR(150),
  ADD COLUMN IF NOT EXISTS entered_by TEXT,
  ADD COLUMN IF NOT EXISTS entered_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS reporting_date DATE,
  ADD COLUMN IF NOT EXISTS retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ADD COLUMN IF NOT EXISTS verified_by TEXT,
  ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS reject_reason TEXT,
  ADD COLUMN IF NOT EXISTS is_manual BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS explicit_unverified_publish BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS unit_original VARCHAR(30) NOT NULL DEFAULT 'quintal',
  ADD COLUMN IF NOT EXISTS min_price_original DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS max_price_original DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS modal_price_original DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS unit_normalised VARCHAR(30) NOT NULL DEFAULT 'Rs/quintal',
  ADD COLUMN IF NOT EXISTS min_price_normalised DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS max_price_normalised DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS modal_price_normalised DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS remarks TEXT,
  ADD COLUMN IF NOT EXISTS supersedes_id TEXT,
  ADD COLUMN IF NOT EXISTS conflict_flag BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS conflict_with_id TEXT;

-- Constraints on mandi_prices (strict positive prices, min <= modal <= max, maker-checker, no future reporting_date)
ALTER TABLE IF EXISTS public.mandi_prices DROP CONSTRAINT IF EXISTS chk_mandi_prices_positive;
ALTER TABLE IF EXISTS public.mandi_prices ADD CONSTRAINT chk_mandi_prices_positive
  CHECK (min_price > 0 AND max_price > 0 AND modal_price > 0);

ALTER TABLE IF EXISTS public.mandi_prices DROP CONSTRAINT IF EXISTS chk_mandi_prices_modal_order;
ALTER TABLE IF EXISTS public.mandi_prices ADD CONSTRAINT chk_mandi_prices_modal_order
  CHECK (min_price <= modal_price AND modal_price <= max_price);

ALTER TABLE IF EXISTS public.mandi_prices DROP CONSTRAINT IF EXISTS chk_mandi_prices_maker_checker;
ALTER TABLE IF EXISTS public.mandi_prices ADD CONSTRAINT chk_mandi_prices_maker_checker
  CHECK (verified_by IS NULL OR entered_by IS NULL OR verified_by <> entered_by);

ALTER TABLE IF EXISTS public.mandi_prices DROP CONSTRAINT IF EXISTS chk_mandi_prices_reporting_not_future;
ALTER TABLE IF EXISTS public.mandi_prices ADD CONSTRAINT chk_mandi_prices_reporting_not_future
  CHECK (reporting_date IS NULL OR reporting_date <= CURRENT_DATE);

CREATE UNIQUE INDEX IF NOT EXISTS uq_mandi_prices_canonical_day_origin
  ON public.mandi_prices (
    COALESCE(market_id, market),
    COALESCE(commodity_id, commodity),
    variety,
    grade,
    unit_original,
    COALESCE(reporting_date::text, market_date),
    origin_class
  );

-- 5. Insert-only Price History
CREATE TABLE IF NOT EXISTS public.mandi_price_history (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  price_id TEXT NOT NULL REFERENCES public.mandi_prices(id) ON DELETE CASCADE,
  action VARCHAR(40) NOT NULL,
  changed_by TEXT NOT NULL,
  changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  old_values JSONB,
  new_values JSONB NOT NULL,
  reason TEXT
);

-- 6. Evidence Uploads (Private Bucket)
CREATE TABLE IF NOT EXISTS public.mandi_evidence (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  price_id TEXT NOT NULL REFERENCES public.mandi_prices(id) ON DELETE CASCADE,
  storage_path TEXT NOT NULL,
  mime VARCHAR(80) NOT NULL CHECK (mime IN ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 5242880),
  uploaded_by TEXT NOT NULL,
  exif_stripped BOOLEAN NOT NULL DEFAULT TRUE,
  uploaded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Price Conflicts
CREATE TABLE IF NOT EXISTS public.mandi_conflicts (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  price_a TEXT NOT NULL REFERENCES public.mandi_prices(id) ON DELETE CASCADE,
  price_b TEXT NOT NULL REFERENCES public.mandi_prices(id) ON DELETE CASCADE,
  reason TEXT NOT NULL,
  status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
  resolved_by TEXT,
  resolution VARCHAR(30) CHECK (resolution IN ('keep_a', 'keep_b', 'keep_both', 'reject_both')),
  resolved_reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  resolved_at TIMESTAMPTZ
);

-- 8. Configurable Freshness & Suspicious-Change Rules
CREATE TABLE IF NOT EXISTS public.mandi_freshness_rules (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  scope VARCHAR(20) NOT NULL DEFAULT 'global' CHECK (scope IN ('global', 'state', 'market', 'commodity')),
  scope_value VARCHAR(150),
  fresh_hours INTEGER NOT NULL DEFAULT 24 CHECK (fresh_hours > 0),
  delayed_hours INTEGER NOT NULL DEFAULT 72 CHECK (delayed_hours > fresh_hours),
  stale_hours INTEGER NOT NULL DEFAULT 168 CHECK (stale_hours >= delayed_hours),
  suspicious_change_pct DOUBLE PRECISION NOT NULL DEFAULT 40.0 CHECK (suspicious_change_pct > 0),
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.mandi_freshness_rules (id, scope, scope_value, fresh_hours, delayed_hours, stale_hours, suspicious_change_pct)
VALUES ('default-global', 'global', NULL, 24, 72, 168, 40.0)
ON CONFLICT (id) DO NOTHING;

-- 9. Data Quality Issues Queue
CREATE TABLE IF NOT EXISTS public.mandi_data_quality_issues (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  issue_type VARCHAR(30) NOT NULL CHECK (
    issue_type IN ('missing_today', 'stale', 'failed_fetch', 'duplicate', 'invalid_range', 'missing_modal', 'suspicious_change')
  ),
  market_id TEXT REFERENCES public.mandi_markets(id) ON DELETE SET NULL,
  commodity_id TEXT REFERENCES public.mandi_commodities(id) ON DELETE SET NULL,
  market_name VARCHAR(150),
  commodity_name VARCHAR(100),
  details JSONB DEFAULT '{}'::jsonb,
  detected_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  status VARCHAR(20) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'resolved', 'dismissed')),
  assigned_to TEXT,
  resolved_at TIMESTAMPTZ
);

-- 10. Mandi Admin Scope (assigned markets or states)
CREATE TABLE IF NOT EXISTS public.mandi_admin_scope (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  user_id TEXT NOT NULL,
  assigned_states JSONB NOT NULL DEFAULT '[]'::jsonb,
  assigned_market_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (user_id)
);

-- 11. Farmer-safe View (Verified, non-test only, never exposes admin-only fields)
CREATE OR REPLACE VIEW public.v_farmer_mandi_prices AS
SELECT
  p.id,
  p.commodity,
  p.variety,
  p.grade,
  p.market,
  p.district,
  p.state,
  p.taluk,
  p.min_price,
  p.max_price,
  p.modal_price,
  p.currency,
  p.unit_original AS unit,
  p.min_price_original,
  p.max_price_original,
  p.modal_price_original,
  p.unit_normalised,
  p.min_price_normalised,
  p.max_price_normalised,
  p.modal_price_normalised,
  COALESCE(p.reporting_date::text, p.market_date) AS reporting_date,
  p.retrieved_at,
  p.source_name,
  p.origin,
  p.source_priority,
  p.is_manual,
  p.verification_status,
  p.conflict_flag
FROM public.mandi_prices p
WHERE p.verification_status = 'verified'
  AND p.is_test = FALSE
  AND (
    p.origin <> 'admin_entered_unverified'
    OR p.explicit_unverified_publish = TRUE
  );

-- 12. RLS Policies
ALTER TABLE public.mandi_commodities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_commodity_aliases ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_sync_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_price_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_evidence ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_conflicts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_freshness_rules ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_data_quality_issues ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mandi_admin_scope ENABLE ROW LEVEL SECURITY;

-- Farmer/public read on verified, non-test mandi_prices only
DROP POLICY IF EXISTS mandi_prices_public_read ON public.mandi_prices;
CREATE POLICY mandi_prices_public_read ON public.mandi_prices
  FOR SELECT USING (
    verification_status = 'verified'
    AND is_test = FALSE
    AND (origin <> 'admin_entered_unverified' OR explicit_unverified_publish = TRUE)
  );

-- Insert-only policies for history & audit
DROP POLICY IF EXISTS mandi_history_admin_read ON public.mandi_price_history;
CREATE POLICY mandi_history_admin_read ON public.mandi_price_history
  FOR SELECT TO authenticated USING (
    EXISTS (SELECT 1 FROM public.admin_users au WHERE au.user_id = auth.uid()::text)
  );

DROP POLICY IF EXISTS mandi_history_admin_insert ON public.mandi_price_history;
CREATE POLICY mandi_history_admin_insert ON public.mandi_price_history
  FOR INSERT TO authenticated WITH CHECK (
    EXISTS (SELECT 1 FROM public.admin_users au WHERE au.user_id = auth.uid()::text)
  );

-- Private storage bucket for evidence
INSERT INTO storage.buckets (id, name, public)
VALUES ('mandi-evidence', 'mandi-evidence', FALSE)
ON CONFLICT (id) DO NOTHING;
