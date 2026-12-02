# Agro AI — Manual Mandi Price Management Inspection (`STEP 0`)

**Date:** 2026-12-01  
**Repository:** `C:\Users\vivek\.antigravity\Agro AI`  
**Current Branch:** `feature/driver-registration` (has uncommitted driver-network changes; left untouched)

---

## 1. Existing Architecture & Stack Findings

Although root `package.json` is named `tanstack_start_ts` (with `src/seo/*` and `@supabase/supabase-js` / `zod`), the live running Agro AI application consists of:
- **Backend:** Python FastAPI (`backend/app/main.py`) + SQLAlchemy (`backend/app/database/models.py`) backed by SQLite (`kisanai.db`) locally and PostgreSQL/Supabase in production.
- **Admin Console:** React + TypeScript + Vite SPA in `admin/src/` (compiled to `admin/dist/` and served by FastAPI at `/admin`).
- **Farmer Web & Mobile App:** `mandi.html` + `js/pages/market.js` + `agro-ai-app/` (Capacitor Android/iOS wrapper).
- **Supabase SQL Migrations:** `supabase/migrations/0002_*.sql` through `0013_*.sql` (no `supabase/functions/` Edge Functions directory exists).

### Existing Mandi Tables & Code
1. **`mandi_prices` (`MandiPriceRecord` in `backend/app/database/models.py`, `supabase/migrations/0008_realtime_mandi_prices.sql`)**:
   - Exists with `commodity`, `market`, `district`, `state`, `min_price`, `max_price`, `modal_price`, `currency`, `unit`, `arrival_quantity`, `arrival_unit`, `market_date`, `source_name`, `source_url`, `fetched_at`, `verification_status`.
   - RLS enabled in `0008_realtime_mandi_prices.sql`.
2. **`mandi_markets` (`MandiMarket` in `backend/app/database/models.py`)**:
   - Exists with `market_name`, `district`, `state`, `market_type`, `data_source`, `is_active`.
3. **Legacy `market_prices` (`MarketPrice` in `backend/app/database/models.py`)**:
   - Used by `backend/app/routers/market.py` (`/api/market/*`).
4. **Missing Tables**:
   - `mandi_commodities` (and commodity aliases), `mandi_sync_runs`, `mandi_price_history`, `mandi_evidence`, `mandi_conflicts`, `mandi_freshness_rules`, `mandi_data_quality_issues`, and `mandi_admin_scope` do **not** exist yet.
5. **Existing Roles & Audit**:
   - `AdminUserRole` (`super_admin`, `admin`, `supervisor`, `staff`, etc.) and `AdminUser` in `backend/app/database/models.py`, plus `user_roles` / `has_role` patterns in Supabase migrations.
   - `AdminAuditLog` (`admin_audit_logs`) exists and will be reused for all Mandi audit entries.
   - Private storage / evidence pattern exists in `backend/app/services/driver_storage.py` and `uploads/`.

---

## 2. Root Cause of Missing Prices & Screen Issues

1. **Missing API Key / Upstream Feed Failures:** `DATA_GOV_IN_API_KEY` / `AGMARKNET_API_KEY` is optional/unset in local environments, and AGMARKNET/e-NAM/Karnataka APMC HTML scrapers fail silently or return partial data without a `mandi_sync_runs` log or a Missing/Stale fallback queue for admins.
2. **Seeded / Demo Fallback Data:** `MandiMarketService.ensure_seed_data()` (`market_service.py`) and `_ensure_reference_mandi_prices()` (`market.py`) inject hardcoded benchmark prices instead of real-only records + manual admin entry.
3. **Hardcoded 10 States / 110 Markets & 21 Commodities:** `GENUINE_APMC_MARKETS` and `MASTER_COMMODITIES` in `backend/app/routers/market.py` are hardcoded lists, causing filters to show markets/states with no data and miss new markets.
4. **Duplicate Commodity Names:** `Paddy` vs `Paddy (Dhan)`, `Soybean` vs `Soyabean`, `Gram (Chana)` vs `Bengal Gram (Chana)` appear as separate entries because there is no canonical `mandi_commodities` + `mandi_commodity_aliases` table.
5. **Misleading `"AGMARKNET Verified"` Badge:** `mandi.html` (`#marketSourceBadge`) displays a static/global `"AGMARKNET Verified"` badge regardless of whether a record came from an official feed or manual entry.
6. **No Maker-Checker or Verification Gate:** `mandi_prices` defaults `verification_status` to `'verified'` with no `entered_by` vs `verified_by` constraint, no evidence attachment, no conflict resolution, and no freshness rules.

---

## 3. Plan: What We Reuse vs. What We Add

### Reuse
- `mandi_prices` & `mandi_markets` (extended with new columns & constraints)
- `admin_audit_logs` (`AdminAuditLog`) for insert-only Mandi audit logging
- `admin_users` / `AdminUserRole` (`super_admin`, `admin` as `mandi_admin`, `supervisor` as `mandi_supervisor`, `staff`) and `backend/app/auth/deps.py`
- Existing FastAPI `/api/market/*` and `/api/markets/*` routers, `admin/src/` React Admin Console, and `mandi.html`

### Add
- **Supabase Migration (`0014_mandi_manual_management.sql`) + SQLAlchemy Models:**
  - Extend `mandi_prices` with `origin`, `source_priority`, `source_ref`, `source_record_id`, `entered_by`, `entered_at`, `reporting_date`, `retrieved_at`, `verified_by`, `verified_at`, `reject_reason`, `is_manual`, `is_test`, `unit_original`, `min_price_original`, `max_price_original`, `modal_price_original`, `unit_normalised`, `min_price_normalised`, `max_price_normalised`, `modal_price_normalised`, `variety`, `grade`, `taluk`, `remarks`, `supersedes_id`, `conflict_flag`, `conflict_with_id`, `origin_class`.
  - Add `mandi_commodities`, `mandi_commodity_aliases`, `mandi_sync_runs`, `mandi_price_history`, `mandi_evidence`, `mandi_conflicts`, `mandi_freshness_rules`, `mandi_data_quality_issues`, `mandi_admin_scope`.
  - Add PostgreSQL RLS policies, `v_farmer_mandi_prices` view (verified & `is_test = false` only), maker-checker `CHECK (verified_by IS NULL OR verified_by <> entered_by)` + trigger/function enforcement, and `SECURITY DEFINER` RPCs.
- **Backend Service & Admin API (`backend/app/services/markets/manual_mandi_service.py`, `backend/app/routers/admin_mandi.py`):**
  - `submit_manual_price`, `review_manual_price`, `resolve_price_conflict`, `expire_old_records`, `detect_data_quality_issues`, `get_evidence_url` (signed, 5-min expiry, EXIF-stripped uploads, 5 MB JPG/PNG/WebP/PDF limit), CSV export (audit-logged).
- **Shared Typed Query Layer (`src/features/mandi/api.ts`):**
  - Shared TypeScript client & types for web and Capacitor mobile app.
- **Admin UI (`admin/src/pages/MandiManagement.tsx`):**
  - Tabs A–H: Overview, Manual Price Update, Missing/Stale Queue, Verification Queue, Conflicts, Price History, Data Source Monitoring, Freshness Rules Editor.
- **Farmer UI Fixes (`mandi.html`, `js/pages/market.js`):**
  - DB-driven filters (only where data exists), alias-merged commodities, per-price source/origin/freshness badges, stale warnings, empty state with last reported price + nearest markets, 50/page server-side paging & search.
