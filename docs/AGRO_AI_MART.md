# Agro AI Mart — Phase 1 (catalogue, sellers, approvals) + Phase 2 (cart, checkout, orders, payments)

Status: **Phases 1 and 2 built on `feature/agro-ai-mart`, not deployed, migrations 0018 + 0019 not applied, checkout OFF by default.** Phase 3 not started. Phase 2 is in §9–§14.
See `MART_INSPECTION.md` for what existed before and the conflicts.

## 1. What Phase 1 does
* **Three separate approvals**, all server-side:
  1. **Seller** (`mart_sellers.status`: draft → submitted → under_review → approved / needs_info / rejected; approved ⇄ suspended).
  2. **Seller-category permission** (`mart_seller_categories`: requested → approved / rejected; approved → revoked). Enforced in the API *and* by a Postgres trigger.
  3. **Each product** (`mart_products.status`: draft → submitted → under_review → approved / needs_changes / rejected; approved ⇄ suspended; archived), with every step in `mart_product_approvals`.
* Sellers can never approve/publish: no seller route writes status, MRP/claim verification or approval fields; request bodies reject unknown fields (422). An admin who is also the seller can't decide on their own account, permission, documents or products. **Maker-checker:** whoever created a product can't approve it (API + DB trigger).
* **Customer visibility** is decided in one place (`services/mart_core.visibility()`), used by every customer endpoint and by the photo endpoint: product approved + active, seller approved, permission approved, category active and publishing enabled, regulated → seller has a verified, unexpired licence with a verified document, attributes valid, approved primary photo (or a Super Admin exception), fresh stock not stale, price not stale. Suspending a product, seller, category or permission hides it on the next request everywhere (website, app, images).
* **Regulated categories** (fertilisers, seeds, crop protection) start **blocked**. Super Admin must enable publishing with an explicit confirmation, and products still need the seller's verified licence. Every product page states that listing approval is not legal authorisation.
* **Claims** (organic, certified, pesticide-free, chemical-free, residue-free, natural): text that mentions one without declaring it is refused; declared claims need the reviewer to tick "claim evidence verified", otherwise approval is refused. Unverified claims are never shown.
* **MRP / discount** shown only when a reviewer verified the MRP. Price can't exceed MRP. Ratings are `null` (only verified purchasers will rate; reviews are not built yet).
* **Money** in integer paise everywhere. **IDs** server-generated: `AGRO-GEN-00001`, `AGRO-FERT-00001`, products `AGRO-P-000001`.
* **Insert-only** history: seller status, permission, product approvals, price, inventory, audit log (Postgres trigger blocks UPDATE/DELETE).

## 2. Defaults I used (from your decisions)
| Decision | Implemented as |
|---|---|
| Regulated categories blocked until enabled | `publishing_enabled=false` for fertilisers/seeds/crop-protection; enabling needs `confirm_regulated_publishing` |
| Pay on Delivery only where already supported | Untouched (Phase 2). The existing produce Mart's PoD flow is unchanged |
| India-wide listing, delivery by serviceable PIN | Products list India-wide; optional `service_pincodes` filters the PIN search; delivery checks come with orders |
| Mart on web = current behaviour | `mart_web_mode=full`, `mart_app_mode=full`; existing produce Mart section in `index.html` untouched |
| Fresh-produce stock window 24 h | `fresh_stock_window_hours=24` (setting) + per-category `stale_stock_hours` |
| Perishable returns configurable per category | `returns_allowed`, `return_window_hours` per category; Fresh Produce defaults to not returnable |
| Bank details | **Last 4 digits + IFSC + holder name only** (no full account number). PAN and UPI stored as HMAC hash (duplicate detection) + masked value |

Defaults I chose where the spec was silent (please confirm): price must be re-confirmed every **30 days** (`price_confirm_days`) or the product hides as `stale_price`; Fertilizer-Only sellers must give a GSTIN; required seller documents = ID proof + address proof (+ fertiliser licence for Fertilizer-Only, + GST certificate when a GSTIN is given); max 8 photos; "low stock" label below 5 units.

## 3. API (one shared API for website and app)
Customer (no login): `GET /api/mart/v1/config`, `/categories`, `/products?q&category&seller_type&min_price_paise&max_price_paise&in_stock&pincode&sort&page&page_size`, `/products/{id|code}`, `/media/{photo_id}?v=webp|original`.
`X-Agro-Client: app|android` → app mode; anything else → web mode. `mart_app_mode=disabled` → 403 for the app; `mart_web_mode=preview_app_required` → web can browse, `ordering` points to the app.

Seller (signed-in): `/api/mart/v1/seller/me`, `/seller/register`, `PATCH /seller/me`, `/seller/me/documents`, `/seller/me/licences`, `/seller/me/submit`, `/seller/categories`, `/seller/me/categories`, `/seller/products` (+ `/{id}`, `/submit`, `/archive`, `/stock`, `/price`, `/photos`, `/photos/{pid}/primary`, `DELETE /photos/{pid}`, `/photos/{pid}/preview`), `/seller/phone/send-otp`. Mobile = the OTP-verified phone login, or SMS OTP during registration for Google accounts.
Rate limits: search 120/min/IP, registration 5/h/user, uploads 60/h/user (DB-backed limiter).

Admin (`/api/admin/mart/v1`, require_admin + MFA): `overview`, `settings` (GET; PATCH Super Admin), `categories` (GET; POST/PATCH Super Admin), `sellers`, `sellers/{id}`, `sellers/{id}/decision`, `documents/{id}/signed-url` (audited), `documents/{id}/decision`, `licences/{id}/decision`, `category-permissions`, `category-permissions/{id}/decision`, `products` (`?queue=true`), `products/{id}`, `products/{id}/preview`, `products/{id}/decision`, `POST products` (admin path), `products/{id}/photos`, `photos/{id}/signed-url`, `photos/{id}/decision`, `audit`.
Roles: read = super_admin, admin, supervisor, seller_reviewer, listing_reviewer, support_agent, analyst · sellers/permissions = super_admin, admin, supervisor, seller_reviewer · products/photos = super_admin, admin, supervisor, listing_reviewer · admin-created products = those + staff · categories/settings/photo exception = super_admin.

## 4. Photos & documents
Private bucket `mart-media` (env `MART_MEDIA_BUCKET`; local dev: `private_uploads/mart-media`, outside every public folder). Uploads: JPG/PNG/WebP (documents also PDF without active content), ≤5 MB, magic-byte check, re-encoded with all metadata (EXIF/GPS) removed. Photos stay private until a reviewer approves them; approval writes a re-encoded copy + a WebP (≤1600 px). Customers only get images through `/api/mart/v1/media/{id}`, which re-checks visibility on every request (cache 5 min). Admins/sellers see private files via 5-minute signed links.

## 5. Where things are
Backend: `backend/app/services/mart_core.py` (rules, visibility, serializers), `services/mart_storage.py`, `routers/mart_v1.py`, `routers/admin_mart_v1.py`, models at the end of the Mart section in `database/models.py` (+ additive columns on `MartCategory`), wired in `main.py`. Migration: `supabase/migrations/0018_agro_ai_mart_phase1.sql`. Tests: `backend/tests/test_mart_phase1.py`.
Admin console: `admin/src/pages/MartMarketplace.tsx` (nav "Mart Marketplace"; the old produce `MartConsole` stays).
Website: `mart.html`, `js/mart/mart-catalogue.js`, `mart-policies.html` (copied to `public/`, added to `scripts/prepare-mobile-dist.mjs`). Not linked from the home page yet (`noindex`).
App: `agro-ai-app/src/lib/martApi.ts` (typed client), `src/pages/Mart.tsx`, route `/mart`, new tile in **More**.

## 6. How to apply (manual — nothing was applied)
1. Review and run `supabase/migrations/0018_agro_ai_mart_phase1.sql` on project `eziigoiirqdsgimfkquv` (SQL editor or `supabase db push`). It extends `mart_categories`, creates the Phase 1 tables, triggers, RLS lock-out, default categories and the private `mart-media` bucket.
2. Set `MART_PII_HASH_SECRET` (≥32 random chars) in the backend environment **before the first seller registers** (otherwise the session secret is used; changing it later breaks PAN/UPI duplicate detection).
3. Deploy backend + website + admin build; run `npm run mobile:build` and `npm run flutter:sync` for the app.
4. Decide whether to link `/mart.html` from the home page / nav (I did not change existing UI).

## 7. Manual steps before Phase 2 / launch
* **Legal review**: seller terms, return/refund policy, grievance policy, seller disclosure on product pages (`mart-policies.html` is a marked draft; no legal text was invented).
* **Licence rules per category**: confirm which licences each regulated category needs (fertiliser dealer authorisation, seed licence, insecticide licence, FSSAI for food) and verification steps; then enable those categories in the console.
* **Grievance officer**: name, designation, email, phone, address → Admin › Mart Marketplace › Settings.
* Payment gateway, GST/TCS and invoicing: see §14 (Phase 2 manual steps).
* **Play Store URL** for `preview_app_required` mode (existing `app_feature_configs` listing verification).
* Optional: move the produce Mart's farmer sellers into `mart_sellers` (not done).

## 8. Known limits
* Catalogue filtering applies the visibility rules in Python over at most 2 000 approved rows per request — fine for launch volumes; move to SQL/materialised view before large catalogues.
* Images are served through the backend (no CDN) so suspensions take effect immediately.
* Existing produce-Mart issues listed in `MART_INSPECTION.md §3` were not changed.

---

# Phase 2 — cart, checkout, orders, payments, delivery, returns, support

## 9. What Phase 2 does
* **Cart** (signed-in users, website + app, same API). One seller per cart/order (`CART_SINGLE_SELLER`) so each payment splits to exactly one seller. The cart stores the price the customer saw.
* **Delivery address + PIN serviceability.** Only PIN codes a Super Admin adds in *Admin › Mart Marketplace › Delivery & payments* are deliverable (each with delivery fee, ETA, Pay on Delivery on/off). Nothing is seeded: until PINs are added nobody can check out. A product's own `service_pincodes` (Phase 1) also applies.
* **Server-side money.** All amounts are integer paise, recomputed at checkout from current prices. **Price change after cart** → `409 PRICE_CHANGED`; the cart shows the new price and the customer must confirm the new total (`expected_total_paise` must match, else `TOTAL_CHANGED`). Orders keep an immutable price snapshot per line (name, price, verified MRP, GST rate, HSN, return policy).
* **Idempotency.** `POST /checkout` requires an `Idempotency-Key` header. Same key + same body → the first response is replayed (`replayed: true`); same key + different body → `409 IDEMPOTENCY_KEY_REUSED`; still running → `409 CHECKOUT_IN_PROGRESS`. Failed attempts release the key.
* **Atomic stock reservation.** One transaction runs `UPDATE … SET stock_qty = stock_qty − n WHERE stock_qty >= n` per line; if any line fails, everything rolls back (`OUT_OF_STOCK`). Online orders hold stock for `reservation_minutes` (default 15); PoD orders commit immediately. Expired holds are released lazily on every checkout / order read and by `POST /api/internal/mart/reservations-sweep` (`Authorization: Bearer $CRON_SECRET`).
* **Payments — Cashfree, sandbox only by default.** Keys come only from server env vars; the browser/app only receives only a short-lived payment session id. The gateway order carries a **Route transfer** of the seller payout to the seller's linked account, **on hold** (released after delivery by ops; automation is Phase 3). A payment counts only when (a) the Checkout signature verifies **and** the server fetches the payment from the gateway, or (b) a webhook with a valid `X-Razorpay-Signature` HMAC over the raw body arrives. Webhooks are deduplicated by `X-Razorpay-Event-Id` and logged. An amount/currency mismatch never confirms an order. A payment that arrives after the hold expired re-reserves stock if available; otherwise the order is cancelled and refunded automatically.
* **No platform-held funds:** online payment is offered only when `split_settlement_enabled` is on **and** the seller has a linked account id; otherwise only PoD (where allowed). Refunds use `reverse_all` to pull the seller's share back.
* **Pay on Delivery** only for PINs with PoD on **and** order total ≤ `pod_max_order_paise` (default 0 = PoD off everywhere). The existing produce-Mart PoD flow is unchanged.
* **Order statuses:** `pending_payment → confirmed → accepted → packed → shipped → delivered`, plus `cancelled`, `expired`, `return_requested`, `returned`. Every change is a conditional update (race-safe) with an insert-only `mart_order_events` row.
* **Cancellation policy:** customers may cancel while `pending_payment` / `confirmed` / `accepted` (Super Admin can tighten this to "until order placed"); sellers may cancel `confirmed` / `accepted` / `packed` with a reason; admins up to `shipped`. Cancelling restocks (unless already shipped) and refunds any captured payment in full.
* **Returns / refunds per category:** each category has `returns_allowed` + `return_window_hours` (Fresh Produce defaults to not returnable). A return is refused (`NOT_RETURNABLE`) if any item is non-returnable — the customer is pointed to a support ticket. Admins approve/reject returns; approval refunds (gateway refund for online; a `manual_pending` refund for PoD that an admin marks done with a reference).
* **Invoices:** issued when the seller ships. GST-registered seller → *Tax Invoice* with CGST+SGST (same state) or IGST; unregistered seller → *Bill of Supply* (no GST charged). Prices are GST-inclusive. GST slab + HSN per category are set by Super Admin; a GST-registered seller in a category without a GST rate cannot be checked out (`TAX_NOT_CONFIGURED`). Number format `{seller_code}/{FY}/{seq}`. Platform name / GSTIN / footer come from `invoice_settings`.
* **Commission:** Super Admin only (`commission_bps` global, per-category override). Snapshotted per order; never shown to customers.
* **Order history** for customers (website `mart.html#orders`, app `/mart/orders`) and sellers (`/seller/orders`; unpaid/expired orders are hidden from sellers).
* **Support tickets** (customer ↔ admin thread, insert-only messages, optional link to the customer's own order, 10 new tickets/hour).
* **Checkout switch:** `mart_checkout_enabled` stays **false**. Switching it on (Super Admin) is refused until `policies_legal_review_done`, `grievance_contact` and `invoice_settings` are set.

## 10. API (Phase 2)
Customer (signed-in): `GET /api/mart/v1/serviceability/{pin}`, `GET|DELETE /cart`, `POST /cart/items`, `PATCH /cart/items/{product_id}` (qty 0 removes), `POST /cart/accept-prices`, `GET|POST /addresses`, `DELETE /addresses/{id}`, `POST /checkout/quote`, `POST /checkout` (Idempotency-Key), `GET /orders`, `GET /orders/{id}`, `POST /orders/{id}/cancel`, `POST /orders/{id}/payment/verify`, `POST /orders/{id}/return`, `GET /orders/{id}/invoice`, `GET|POST /support/tickets`, `GET /support/tickets/{id}`, `POST /support/tickets/{id}/messages`.
Gateway: `POST /api/payments/webhook` is the single URL registered in Cashfree (no login; HMAC + dedupe; routes Mart orders and plan purchases). `POST /api/mart/v1/payments/webhook/cashfree` also works for Mart-only.
Seller: `GET /seller/orders`, `GET /seller/orders/{id}`, `POST /seller/orders/{id}/accept|pack|ship|deliver|cancel` (ship needs courier + tracking; PoD delivery needs the exact cash amount).
Admin (`/api/admin/mart/v1`): `orders`, `orders/{id}`, `orders/{id}/cancel` (support and up), `orders/{id}/refund` (admin / super admin only), `orders/{id}/return-decision` (support and up; partial amount admin only), `refunds`, `refunds/{id}/manual-done`, `serviceability` + `PUT serviceability/{pin}` (super admin), `PUT sellers/{id}/payout-account` (super admin), `payments/status` (never shows key values), `payments/events`, `tickets`, `tickets/{id}`, `tickets/{id}/reply`.
New settings: `commission_bps`, `pod_max_order_paise`, `reservation_minutes`, `split_settlement_enabled`, `invoice_settings`, `customer_cancel_until`. New category fields: `gst_rate_bps`, `hsn_code`, `commission_bps`.
Internal: `POST /api/internal/mart/reservations-sweep` (CRON_SECRET).
Rate limits: checkout 10/min/user, tickets 10/h/user, ticket messages 60/h/user.

## 11. Where things are (Phase 2)
Backend: `services/mart_orders.py` (cart, quote, checkout, reservations, payment confirmation, refunds, returns, invoices, tickets), `services/mart_payments.py` (gateway adapter), `routers/mart_v1_orders.py`, `routers/admin_mart_v1_orders.py`, models at the end of the Mart section in `database/models.py`, wired in `main.py`. Migration `supabase/migrations/0019_agro_ai_mart_phase2.sql`. Tests `backend/tests/test_mart_phase2.py`.
Admin console: new tabs **Orders**, **Support**, **Delivery & payments**; checkout / commission / PoD / invoice settings; GST / HSN / commission / return hours per category.
Website: `js/mart/mart-checkout.js` (cart, address, quote, checkout, Cashfree Checkout, orders, printable invoice, help), loaded by `mart.html`.
App: `agro-ai-app/src/lib/martApi.ts` (typed Phase 2 client), `src/pages/MartOrders.tsx`, routes `/mart/cart`, `/mart/orders`, `/mart/orders/:id`, `/mart/help`; Add to cart on the product page.

## 12. Tests as run
`python -m pytest backend/tests -q` from the repo root → **429 passed** (415 before + 14 Phase 2). Phase 2 covers: double-click checkout (one order, replay), concurrent last-item purchase (4 threads, exactly one order, stock 0), failed / duplicated / forged webhooks, amount mismatch, browser callback verified with the gateway, gateway failure rolls back stock, price change after cart, reservation expiry + late payment (re-reserve, and auto-refund when the stock is gone), cancel + refund, partial refund, PoD limits and serviceability, perishable return refusal + support ticket, single-seller cart, seller isolation, Super-Admin-only settings. The gateway is an in-memory fake (no network, no real keys, no money). Admin `tsc --noEmit` + `npm run build` OK; app `npm run build` OK; `mart.html` cart/orders routes checked in the browser (signed-out state, no console errors).

## 13. Known limits / not built in Phase 2
* Releasing Route transfer holds to sellers after delivery is manual (gateway dashboard).
* No courier integration (the seller types courier + tracking). No ratings/reviews. No cancelling single lines of an order. No TCS (GST §52) calculation or GSTR-8 reporting.
* App online payment loads Cashfree's web Checkout inside the WebView; the native Cashfree SDK is not integrated. If the WebView blocks it, customers can still use PoD or the website.
* The printable invoice is on the website; the app shows the invoice number.
* The produce Mart (`/api/mart/*`) is unchanged.

## 14. MANUAL STEPS (Phase 2) — none of this was done for you
1. **Legal / CA review before any real payment:** marketplace model with gateway split settlement (Agro AI never holds sellers' money), seller agreement covering Route linked accounts and holds, cancellation / return / refund policy text in `mart-policies.html`, GST treatment (TCS under §52 for e-commerce operators, GSTR-8, invoice format, place of supply), PoD cash handling by sellers, Consumer Protection (E-Commerce) Rules disclosures, grievance officer.
2. **Gateway account:** create a Cashfree Payments account and complete KYC. Start in **sandbox**. For split settlement enable **Easy Split**, create a vendor per test seller and enter each seller's Cashfree **vendor id** in *Delivery & payments*. Seller-payout hold-until-delivery is a Cashfree Easy Split setting to confirm in the dashboard; it is not controlled by this code.
3. **Server env vars (never in code, never `VITE_*`):** `MART_PAYMENT_PROVIDER=cashfree`, `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY` (also signs webhooks), `CASHFREE_ENV=sandbox`, `CRON_SECRET` (already used by driver jobs). Production is refused unless you also set `CASHFREE_ENV=production` **and** `MART_PAYMENTS_ALLOW_LIVE=true` — only after step 1.
4. **Webhook:** in the Cashfree dashboard (Developers → Webhooks → Add Endpoint) add `https://www.agroai.live/api/payments/webhook`, pick the latest webhook version, and enable `PAYMENT_SUCCESS_WEBHOOK`, `PAYMENT_FAILED_WEBHOOK`, `PAYMENT_USER_DROPPED_WEBHOOK` and `REFUND_STATUS_WEBHOOK`. Cashfree signs with the same secret key; there is no separate webhook secret.
5. **Cron:** call `POST /api/internal/mart/reservations-sweep` every 5 minutes with `Authorization: Bearer $CRON_SECRET` (holds also release lazily).
6. **Apply migration** `supabase/migrations/0019_agro_ai_mart_phase2.sql` after 0018 (SQL editor or `supabase db push`).
7. **Configure in the console (Super Admin):** serviceable PIN codes (+ fees, PoD), GST slab + HSN per category, commission, PoD limit, invoice settings, return windows per category, legal-review flag + grievance contact — and only then switch on checkout and split settlement.
8. **CSP:** `sdk.cashfree.com`, `payments.cashfree.com`, `payments-test.cashfree.com`, `sandbox.cashfree.com` and `api.cashfree.com` are allowed in `backend/app/main.py` and `vercel.json`.
9. Rebuild and deploy backend, website, admin and app (`npm run mobile:build`, `npm run flutter:sync`) — nothing was deployed.
