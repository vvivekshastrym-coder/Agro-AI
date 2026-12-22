# SUBSCRIPTION_FINDINGS.md (File 22, step 1: inspection)

Branch: `feature/subscription-plans` (from `main` at `9bfb633`). Nothing deployed. Cashfree stays SANDBOX for testing.
Date of inspection: 2026-12-21.

## 0. Stack note (prompt vs repo)
The prompt says "Supabase secrets" and edge functions. This repo is **FastAPI (`backend/`) + static HTML + the React app in `agro-ai-app/`**, served on Vercel. So: secrets are Vercel environment variables, server logic is FastAPI routers/services, and the database is Postgres (Supabase) via SQLAlchemy models. This file follows the repo, not the prompt wording.

## 1. File 21 (Cashfree) is already in `main`
Reusable, do not rebuild:
- `services/mart_payments.py`: Cashfree adapter (rupee/paise conversion, signature check, refunds, order payments lookup).
- `routers/payments.py`: `POST /api/payments/create-order`, `POST /api/payments/verify-payment` (server asks Cashfree; browser is never proof), one webhook URL `POST /api/payments/webhook` (HMAC, de-duplicated, amount/currency checked, routes Mart orders vs plan orders).
- Tables `payment_orders`, `payment_transactions`, `payment_webhook_events`.

NOT in File 21 yet (needed here): a pending-payment re-check job, Cashfree refunds for plan orders (see 3.9), renewal reminders, and a `sandbox/production` marker on orders.

## 2. What exists for plans and limits
| Piece | Where | State |
|---|---|---|
| Plans | `subscription_plans`, `subscription_plan_versions` (price in minor units, billing_interval, benefits JSON, is_published), `plan_entitlements` (feature_key, enabled, usage_limit, limit_period) | Exists, versioned. Versions become immutable once published. No Kannada name field, no hidden flag, no sort order. |
| Subscriptions | `user_subscriptions` (status, period start/end, cancel_at_period_end) | Exists. No `pending`, `payment_failed`, `refunded` states; no `environment`; no link to the paying order. Purchases `supersede` the old row (history kept). |
| Usage | `subscription_usage` (user, feature, period_start, used) | Exists. Updated by read-then-write, **not atomic**. |
| Free daily diagnosis | `diagnosis_quota_daily` + `diagnosis_quota_config`, IST day, atomic, idempotent request log (`services/diagnosis_quota.py`) | Exists and well built. Free limit is **3/day** (matches the owner decision in the prompt, not 10). Applies to **every** account, including paid ones. |
| AgroGPT limits | `services/ai_limits.py`: per-day and per-hour message caps (30/day, 10/hour defaults), guest-per-IP cap, spend cap | Exists. Separate from plans. |
| Entitlement engine | `auth/entitlements.py` `check_and_consume_entitlement` | Exists but has the problems in section 3. |
| Farmer API | `routers/plans.py`: `GET /api/plans`, `GET /api/plans/me`, `POST /api/plans/cancel` | Exists. |
| Admin | `admin.py` plan routes (create plan, add version, **publish = Super Admin only**, status, delete); `admin/src/pages/PlanManager.tsx`, `PaymentOrders.tsx` | Exists. Publishing is Super Admin only, but there is **no Admin draft -> request approval step** and no version undo. |
| Farmer UI | `plans.html` (website). No Plans/Buy screen found in `agro-ai-app/src`. | Website only. |
| Jobs | `CRON_SECRET` bearer pattern used by Mart/logistics jobs; `crons` block in `vercel.json` | Pattern exists, reuse it. |
| Notifications | WhatsApp helpers exist (`farmer_app.py`, `company_partners.py`) | Exists; confirm it is production-ready before relying on it. |
| `membership_plans` switch | not found by that name in `backend/app` | See question list: if it lives in the admin settings table I will find and wire it. |

## 3. Problems that conflict with the prompt (must be fixed)
1. **Three separate limit systems** disagree: `FREE_TIER_LIMITS` (5 diagnoses and 15 chats per *month*), the daily diagnosis quota (3/day), and `ai_limits` (30 AgroGPT/day). A farmer sees different numbers depending on the screen.
2. **Paid plans do not raise the diagnosis limit.** `diagnosis.py` calls the entitlement check with `consume=False` and the daily Free quota applies to everyone. A Pro buyer would still be capped at 3/day and paid usage is never counted.
3. **AgroGPT `/chat` swallows the "limit reached" error** (`except 402: pass`). Only `/chat/stream` enforces it. This is a bypass.
4. **Usage counting is not atomic** (read, then +1, then commit). Two simultaneous requests can both pass on the last credit.
5. **Credit is not returned when the AI fails** for AgroGPT (the consume happens before the model call).
6. **No published plans means unlimited free access** (`published_plans_count == 0`). Fine today, wrong once plans exist; Free must then be a real, limited plan.
7. **Cancel ends the plan immediately.** `POST /api/plans/cancel` sets status to `cancelled` even when `immediate=false`, and the engine only honours `active`, so the farmer loses a period they already paid for. The prompt says the plan runs to its end date.
8. **Free usage period is the calendar month (UTC)**, paid is the purchase date. The prompt wants Free reset at midnight IST (daily) and paid reset per billing period. The paid part is right; the Free part needs the unified engine.
9. **Refunds for plan orders are manual bookkeeping.** `mark-refunded` records a refund and cancels the subscription but does **not** call Cashfree and does not require Super Admin approval (payment manager and admin can do it).
10. **No pending-payment reconciliation, renewal reminders, upgrade/downgrade logic, add-on product, GST setting, receipts, or Kannada plan text.**
11. **One free tier per phone number**: not enforced beyond the account (to check against auth flow).

## 4. Proposed design (extends what exists; no second payment system)
- **One entitlement service** replaces the three: resolves account -> active plan (or Free) -> feature limit, with `limit_period` `daily_ist` (Free) or `billing_period` (paid). Atomic counter via a single conditional `UPDATE ... WHERE used < limit` (same technique as `diagnosis_quota.py`). Diagnosis keeps its idempotent request log; paid limits plug into the same reservation. Failed AI calls release the credit.
- **Plans data** stays in the existing tables, adding: Kannada name/description, hidden flag, sort order, `is_addon`. Plans, prices and limits are entered in admin, not hardcoded. A seed script loads only the proposed table as **drafts** (nothing published, Premium hidden).
- **Admin change flow**: Admin saves a draft change request; Super Admin approves and publishes (new table `plan_change_requests`); version history and undo-by-republish of the previous version. Price changes apply to new purchases and renewals only, never to a paid period.
- **Subscription rows** gain `environment` (sandbox/production), `status` values `pending/active/expired/cancelled/refunded/payment_failed`, and `source_payment_id`. Sandbox orders are excluded from every revenue report.
- **Purchase** (prepaid periods): reuse create-order/verify/webhook; activation only on confirmed payment; renewal before expiry extends from the current end date; fall back to Free at expiry (history kept).
- **Jobs** (CRON_SECRET): re-check pending Cashfree orders; renewal reminders at 5 days, 1 day, and expiry day; expire subscriptions.
- **Refunds** for plan orders go through the Cashfree refund API, requested by Admin and approved by Super Admin, written to an append-only ledger.
- **Admin screens**: plans editor with approvals, subscribers + one-farmer view, manual adjustment (Super Admin, reason mandatory, audited), real-data revenue/usage dashboard (sandbox excluded), cost-per-use field (empty until recorded; nothing invented), alerts.
- **App and website** show remaining credits and reset date from `GET /api/plans/me` (server numbers only). In-app Buy button behind its own switch, OFF by default.

## 5. Rules that need your decision
**Upgrade credit rule (proposal, needs your approval):** on upgrade, the unused part of the current plan is credited to the new price: `credit = price_paid x (days_remaining / days_in_period)`, rounded down to whole rupees, never more than the new price; the new period starts immediately for the full length and the old plan ends. No cash refund of the credit. Downgrade applies at the end of the current period, no credit.

**Questions I need answered** (also asked in chat): Free AgroGPT per day, GST included or extra and whether to issue invoices now, upgrade rule above (yes/no), prepaid periods agreed, refund rule.

## 6. Google Play Billing
See `PLAY_BILLING_FINDINGS.md` (to be written after verifying the current Play policy for India). Existing `PLAY_BILLING_NOTES.md` says digital subscriptions in a Play app need Google Play Billing; I will not enable in-app purchase and will not add website payment links inside the app until you decide.

## 7. Risks
- Changing how limits are enforced affects live Diagnose and AgroGPT. I will ship behind a switch (old behaviour stays until you turn it on) and test both.
- Production DB changes need a backup first. I will write migration SQL and **not run it** against production.
