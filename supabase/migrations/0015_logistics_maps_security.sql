-- Agro AI — Logistics Maps, App-Only Access & API Security (Phase A Migration 0015)

-- 1. Farm-Gate GPS Pins (India bounding box validated)
CREATE TABLE IF NOT EXISTS public.farm_gate_pins (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  user_id TEXT NOT NULL,
  label VARCHAR(120) NOT NULL,
  lat DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN 6.5 AND 37.6),
  lng DOUBLE PRECISION NOT NULL CHECK (lng BETWEEN 68.0 AND 97.5),
  photo_url VARCHAR(500),
  access_notes TEXT,
  verified_by_driver BOOLEAN NOT NULL DEFAULT FALSE,
  verified_by_driver_id TEXT,
  verified_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Pickup & Delivery Locations (Multi-point trips)
CREATE TABLE IF NOT EXISTS public.logistics_locations (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  trip_id TEXT NOT NULL,
  point_type VARCHAR(20) NOT NULL CHECK (point_type IN ('pickup', 'delivery')),
  sequence_order INTEGER NOT NULL DEFAULT 1,
  farm_pin_id TEXT REFERENCES public.farm_gate_pins(id) ON DELETE SET NULL,
  address TEXT NOT NULL,
  lat DOUBLE PRECISION CHECK (lat IS NULL OR (lat BETWEEN 6.5 AND 37.6)),
  lng DOUBLE PRECISION CHECK (lng IS NULL OR (lng BETWEEN 68.0 AND 97.5)),
  contact_name VARCHAR(120),
  contact_phone VARCHAR(30),
  access_notes TEXT,
  time_window_start TIMESTAMPTZ,
  time_window_end TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Driver Foreground Location Consent & Sharing State per Trip
CREATE TABLE IF NOT EXISTS public.trip_location_consents (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  trip_id TEXT NOT NULL UNIQUE,
  driver_id TEXT NOT NULL,
  consent_granted BOOLEAN NOT NULL DEFAULT FALSE,
  sharing_active BOOLEAN NOT NULL DEFAULT FALSE,
  granted_at TIMESTAMPTZ,
  stopped_at TIMESTAMPTZ,
  retention_expires_at TIMESTAMPTZ
);

-- 4. Shared Atomic Rate-Limit Counter Store
CREATE TABLE IF NOT EXISTS public.api_rate_limits (
  bucket_key VARCHAR(200) PRIMARY KEY,
  window_start TIMESTAMPTZ NOT NULL,
  hit_count INTEGER NOT NULL DEFAULT 1,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Rate Limit Violations & Abuse Blocks
CREATE TABLE IF NOT EXISTS public.rate_limit_violations (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  user_id TEXT,
  ip_address VARCHAR(64),
  endpoint VARCHAR(200) NOT NULL,
  status_code INTEGER NOT NULL,
  reason TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.abuse_blocks (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  subject_key VARCHAR(200) NOT NULL UNIQUE,
  subject_type VARCHAR(20) NOT NULL CHECK (subject_type IN ('user', 'ip', 'device')),
  reason TEXT NOT NULL,
  blocked_until TIMESTAMPTZ NOT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Map Provider Usage & Cost Budget Protection
CREATE TABLE IF NOT EXISTS public.map_usage_counters (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  period_key VARCHAR(20) NOT NULL, -- YYYY-MM-DD or YYYY-MM
  period_type VARCHAR(10) NOT NULL CHECK (period_type IN ('daily', 'monthly')),
  sku VARCHAR(60) NOT NULL,
  call_count INTEGER NOT NULL DEFAULT 0,
  estimated_cost_inr DOUBLE PRECISION NOT NULL DEFAULT 0,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  UNIQUE (period_key, period_type, sku)
);

CREATE TABLE IF NOT EXISTS public.map_budget_config (
  id TEXT PRIMARY KEY DEFAULT 'default',
  daily_budget_inr DOUBLE PRECISION NOT NULL DEFAULT 250.0,
  monthly_budget_inr DOUBLE PRECISION NOT NULL DEFAULT 5000.0,
  hard_stop_active BOOLEAN NOT NULL DEFAULT FALSE,
  last_provider_error TEXT,
  last_provider_request_id VARCHAR(150),
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.map_budget_config (id, daily_budget_inr, monthly_budget_inr, hard_stop_active)
VALUES ('default', 250.0, 5000.0, FALSE)
ON CONFLICT (id) DO NOTHING;

-- 7. App-Only Feature Configs & Waitlist
CREATE TABLE IF NOT EXISTS public.app_feature_configs (
  feature_key VARCHAR(60) PRIMARY KEY,
  enabled_globally BOOLEAN NOT NULL DEFAULT TRUE,
  web_mode VARCHAR(30) NOT NULL DEFAULT 'full' CHECK (web_mode IN ('full', 'preview_app_required')),
  app_mode VARCHAR(20) NOT NULL DEFAULT 'full' CHECK (app_mode IN ('full', 'disabled')),
  play_store_url VARCHAR(500) DEFAULT '',
  android_package_id VARCHAR(120) DEFAULT 'com.agroai.kisan',
  play_listing_verified BOOLEAN NOT NULL DEFAULT FALSE,
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

INSERT INTO public.app_feature_configs (feature_key, enabled_globally, web_mode, app_mode) VALUES
  ('logistics_booking', FALSE, 'preview_app_required', 'full'),
  ('agro_mart_ordering', TRUE, 'full', 'full'),
  ('agro_gpt', TRUE, 'full', 'full'),
  ('membership_plans', TRUE, 'full', 'full')
ON CONFLICT (feature_key) DO NOTHING;

CREATE TABLE IF NOT EXISTS public.app_launch_waitlist (
  id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
  user_id TEXT,
  email VARCHAR(200),
  phone VARCHAR(30),
  feature_key VARCHAR(60) NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.farm_gate_pins ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.logistics_locations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trip_location_consents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.api_rate_limits ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rate_limit_violations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.abuse_blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.map_usage_counters ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.map_budget_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.app_feature_configs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.app_launch_waitlist ENABLE ROW LEVEL SECURITY;
