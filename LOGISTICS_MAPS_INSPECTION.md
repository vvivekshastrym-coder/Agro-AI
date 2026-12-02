# Agro AI — Logistics Maps, App-Only Access & API Security Inspection (`STEP 0`)

**Date:** 2026-12-01  
**Current Branch:** `feature/driver-registration` (uncommitted driver-registration work present; target branch `feature/logistics-maps` should be branched cleanly once user confirms or stashes)

---

## 1. Current State & Existing Assets

### Backend & Database
- **Backend Framework:** Python **FastAPI** (`backend/app/main.py`) + SQLAlchemy (`backend/app/database/models.py`) + Supabase PostgreSQL migrations (`supabase/migrations/0002`–`0014`). No `supabase/functions/` Edge Functions directory exists.
- **Map Provider Abstraction:** `backend/app/services/map_provider.py` already defines `MapProvider` (`geocode`, `route`, `distance`), `MapResult`, and `NoopMapProvider` returning `{available: false, reason: "Maps are coming soon..."}`.
- **Logistics & Driver Registration:**
  - `backend/app/routers/logistics.py`: has trip lifecycle endpoints (`/search`, `/trips`, `/accept`, `/reject`, `/arrive`, `/start`, `/complete`, `/cancel`, `/track`, `/drivers/location`, WebSocket `/ws/trip/{trip_id}`).
  - **Conflict / Gap Found:** `logistics.py` reads `GOOGLE_MAPS_API_KEY` directly, falls back to **OSRM** and **`haversine * 1.30` guessed distances** (lines 31–32), and does not enforce per-user/per-IP atomic rate limits, budget caps, or `logistics_booking_enabled` feature gating.
  - `backend/app/routers/drivers.py`, `admin_drivers.py`, `logistics_partners.py`, `company_partners.py`, `admin_company_partners.py`, and `drive.html` handle driver & transport company registration, partner login, and application status — these **stay on the web**.
- **Feature Flags (`platform_features`):**
  - `backend/app/services/feature_control.py` + `PlatformFeature` / `PlatformFeatureHistory` already provide server-authoritative feature states (`ENABLED`, `DISABLED`, `MAINTENANCE`, `EMERGENCY_SHUTDOWN`, `SCHEDULED`), but do **not** yet have `web_mode` (`full | preview_app_required`) and `app_mode` (`full | disabled`) or `play_store_url` / `android_package_id` verified config.
- **Plans & Payments:**
  - `backend/app/routers/plans.py` and `payments.py` implement server-determined pricing (`SubscriptionPlan`, `SubscriptionPlanVersion`, `UserSubscription`) with **Razorpay** (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` in env). No Google Play Billing verification exists yet.
- **Capacitor & Mobile App:**
  - `capacitor.config.ts`: `appId: "com.agroai.kisan"`, `appName: "Agro AI"`, `webDir: "agro-ai-app/dist"`, `androidScheme: "https"`.
  - `agro-ai-app/` is a React + Vite + Tailwind app.
- **Environment Keys Present (names only, no values):**
  - `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `SUPABASE_JWKS_URL`, `DATABASE_URL`, `DIRECT_URL`, `RAZORPAY_KEY_ID`, `RAZORPAY_MERCHANT_ID`, `RAZORPAY_KEY_SECRET`, `SERVER_SESSION_SECRET`, `SUPER_ADMIN_PASSWORD`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER`.
  - **Note:** `GOOGLE_MAPS_SERVER_KEY` / `GOOGLE_MAPS_API_KEY` is **not** currently set in `.env`.

---

## 2. Conflicts & What We Reuse vs. Add

### Conflicts Identified
1. `logistics.py` currently uses `haversine * 1.30` and unauthenticated OSRM fallback — must be replaced in Phase A by `MapProvider` (`GoogleProvider` + `NoopMapProvider` returning `{available: false}`, never guessed ETAs/distances).
2. `logistics.py` trip booking endpoints are not gated by `logistics_booking_enabled` / `web_mode: preview_app_required`.
3. Existing rate limiting (where present) is not backed by a shared atomic Postgres/Redis store across serverless/worker instances.
4. `agro-ai-app` uses a WebView (`https` scheme); therefore Google Maps JS in WebView requires an **HTTP referrer-restricted** browser key (not Android package + SHA-1), whereas a native `@capacitor/google-maps` plugin would use an **Android SDK key restricted by package + SHA-1**.

### Reuse
- `backend/app/services/map_provider.py` (`MapProvider` protocol + `NoopMapProvider`)
- `backend/app/services/feature_control.py` (`PlatformFeature`, `PlatformFeatureHistory`)
- `backend/app/routers/drivers.py`, `logistics_partners.py`, `company_partners.py`, `drive.html` (kept on web)
- `backend/app/database/models.py` (`Driver`, `LogisticsTrip`, `DriverLocation`, `TripEvent`, `AdminAuditLog`)
- `admin/src/` React Admin Console

### Add in Phase A (after your confirmation)
- Postgres atomic rate-limit & daily/monthly map-budget counter tables (`api_rate_limits`, `map_usage_counters`, `abuse_blocks`), central middleware, `GoogleProvider` (Routes API, Geocoding, Places), farm-gate GPS pins (`farm_gate_pins` with India bounds validation), pickup/delivery locations, delivery status audit trail, foreground-only trip location consent, per-feature `web_mode`/`app_mode` flags, waitlist "Notify me" table, and Super Admin controls.
