# Agro AI Mart — Step 0 inspection (before Phase 1)

Branch: `feature/agro-ai-mart`, created from `feature/driver-login-experience` **with that branch's uncommitted WIP left in the working tree, uncommitted** (driver network, logistics maps, mandi management, SMS, diagnosis fixes). Nothing from that WIP was committed or discarded.

Real stack (the brief's "TanStack Start + Supabase Edge Functions" does not match this repo): FastAPI backend (`backend/app`), static-HTML website (`*.html`, mirrored to `public/`), React admin console (`admin/src` → `public/admin`), Android app = `agro-ai-app` (React/Vite) wrapped by Capacitor and the Flutter shell. Supabase provides auth/storage; SQL migrations in `supabase/migrations/` (latest `0017`).

## 1. What Mart pieces already exist

### 1a. A produce-only "farm-to-consumer" Mart (working, live on the website)
| Piece | Where | Notes |
|---|---|---|
| Router, 1931 lines | `backend/app/routers/mart.py` (`/api/mart/*`, admin at `/api/admin/mart/*`) | Fresh vegetables/fruits/greens only. Listings, PIN-code serviceability, **orders with Pay on Delivery/Pickup (cash/UPI direct to farmer)**, idempotent order placement with stock decrement, Harvest Circle (pre-harvest demand pledges), Surplus Rescue, Trust Passport, reviews, saved items, waitlist, AI listing draft, seller ("Seller Hub") apply/listings/orders/earnings. |
| Tables (SQLAlchemy only — **no Supabase migration defines them**; created by `create_all` in dev) | `models.py` 1470–1775: `mart_categories`, `mart_catalog_items`, `mart_service_regions`, `mart_seller_profiles`, `mart_listings`, `mart_orders`, `mart_order_items`, `mart_order_status_history`, `mart_order_idempotency`, `mart_waitlist`, `mart_harvest_offers`, `mart_harvest_demands`, `mart_product_reviews`, `mart_saved_items`, `mart_bulk_buying_groups` | Seed data (4 produce categories + items + pilot listings) only when `demo_data_enabled()`. |
| Website UI | `index.html` ~1930–2530 + JS ~9580–10330 (mirrored in `public/index.html`) | Mart tab: PIN chooser, category bar, Surplus Rescue / Harvest Circle / Harvested-today rails, listings grid, cart, "Confirm Order · Pay on Delivery", Seller Hub portal, honest empty state + waitlist. |
| Admin UI | `admin/src/pages/MartConsole.tsx` (tab `mart`) | Seller applications, listing review queue, orders, waitlist for the produce Mart. |
| Tests | `backend/tests/test_mart_marketplace.py` | |

### 1b. Inputs comparison listings (separate, read-only)
`backend/app/routers/marketplace.py` → `/api/market/inputs` (+ `/inputs/{id}/inquiries`), tables `marketplace_sellers/products/inquiries`, seeds/fertiliser/pesticide price comparison with 7-day freshness. App screen `agro-ai-app/src/pages/InputsCompare.tsx`, admin `InputsCatalog.tsx`. Not a selling flow.

### 1c. Reusable infrastructure
* **Private documents + signed URLs** — `services/driver_storage.py`: magic-byte sniffing, 5 MB cap, Pillow re-encode that drops EXIF/GPS, active-PDF rejection, Supabase private bucket or local dir outside public folders, 5-minute signed URLs. Reused (imported) by the new `services/mart_storage.py`.
* **Admin gate** — `routers/admin.py: require_admin(*roles)` (AdminUser row, session version, lockdown, MFA aal2, role). Roles already include `seller_reviewer` and `listing_reviewer` — used for Mart.
* **Audit** — `admin_audit_logs` (UPDATE/DELETE revoked in Postgres by 0010/0011). Mart gets its own insert-only `mart_audit_log` because sellers (non-admins) act too.
* **Maker-checker** — mandi prices: `CHECK (verified_by <> entered_by)`. Same idea applied to admin-created products.
* **Rate limiting** — `services/security_rate_limiter.check_rate_limit` (DB-backed, works across serverless instances).
* **Phone OTP** — `routers/auth.py` send + `routers/drivers.consume_phone_otp` (3 attempts, expiry, constant-time). Reused for seller mobile verification of Google-signed accounts.
* **Validators** — `services/driver_validators.py` (Indian phone E.164, PIN, IFSC, UPI). Reused.
* **Feature flags** — two systems: static matrix `auth/feature_access.py` (web/app modes, `client_platform()` from `X-Agro-Client`), and DB `app_feature_configs` via `app_access_service.evaluate_feature_access` (has an `agro_mart_ordering` key = full/full). Plus `platform_features` (feature_control). Roles: `user_roles` + `has_role()` in Supabase (0011), `AdminUser.role` in the backend.

## 2. Conflicts and how Phase 1 handles them
| Conflict | Decision |
|---|---|
| Spec names `mart_categories`; the produce Mart already owns that table (id/slug/name_en/name_hi/name_kn/icon/sort_order/is_active). | **Extend it additively** (parent_id, local_names, regulated, publishing_enabled, allowed_seller_types, field_set, required_fields, required_documents, stale/returns settings, timestamps). Existing produce rows keep working; old code ignores new columns. |
| Produce Mart has its own sellers (`mart_seller_profiles`, farmer-only, `phone_verified` defaults **True** without OTP) and listings (`mart_listings`, no photo moderation, no category permission). | New Phase 1 tables are separate: `mart_sellers`, `mart_seller_categories`, `mart_products`, … Old tables untouched. A later migration can move produce farmers into `mart_sellers` — **not done** (needs your decision). |
| Produce Mart already takes orders with Pay on Delivery on the website. Phase 1 says "no cart/checkout". | Phase 1 catalogue shows "Ordering opens soon" (flag `mart_checkout_enabled`, default false). **The existing produce ordering is an existing feature and was left as is** ("preserve existing features" / "Mart on web = current behaviour"). |
| `/api/mart/*` paths are taken. | New shared API lives under `/api/mart/v1/*` (customer + seller) and `/api/admin/mart/v1/*` (admin). |
| `agro_mart_ordering` flag exists in `app_feature_configs`. | Phase 1 flags (`mart_web_mode`, `mart_app_mode`, `mart_checkout_enabled`, windows) live in new `mart_settings`; `agro_mart_ordering` untouched. |

## 3. Problems noticed in the existing produce Mart (NOT fixed — outside Phase 1 scope; listed as follow-ups)
* `GET /api/mart/listings/{id}` returns `seller.contact_phone` to anyone and does not re-check the seller is still APPROVED (a suspended seller's listing stays reachable by direct id).
* `HarvestDemandCreateRequest.contact_phone` defaults to `"9999999999"` (a fake value).
* `MartSellerProfile.phone_verified` defaults to `True` without an OTP check.
* `mart_*` produce tables have no Supabase migration (rely on `create_all`), and therefore no RLS.
* Prices are integer paise already (good); stock is float.

## 4. Android app
`agro-ai-app` has no Mart screen today (it has `Market.tsx` = mandi prices, `InputsCompare.tsx`). Phase 1 adds a new `Mart` page (new screen, reachable from **More**); no existing screen's design is changed.
