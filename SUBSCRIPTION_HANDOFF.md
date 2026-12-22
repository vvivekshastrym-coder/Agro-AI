# File 22 hand-off

**Secrets / env:** `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY` (already in Vercel; **rotate the production secret, it was pasted in chat**),
`CASHFREE_ENV=sandbox` (keep until approved), `CRON_SECRET` (needed for the job), optional `PUBLIC_SITE_URL`, `PLAN_ENFORCEMENT=on|off` (overrides the admin switch).
**Switches:** `plan_enforcement` (Super Admin, default OFF). In-app Buy: not built, OFF.
**Cashfree webhook:** `https://www.agroai.live/api/payments/webhook`; events PAYMENT_SUCCESS, PAYMENT_FAILED, PAYMENT_USER_DROPPED, REFUND_STATUS.
**Job:** `/api/payments/jobs/maintenance` (daily 01:00 UTC in vercel.json; Hobby cron limit. Run more often from an external scheduler with the CRON_SECRET bearer if needed).
**Order of go-live:** 1) back up DB, deploy branch (migration `subscription_v1` runs at startup); 2) run `python -m backend.scripts.seed_subscription_plans_draft`;
3) Admin reviews drafts, requests approval; Super Admin publishes; 4) sandbox test a purchase, upgrade, refund; 5) turn enforcement ON; 6) only then talk about `CASHFREE_ENV=production`.
**Admin API:** `/api/admin/subscriptions/*` (enforcement, plan-approvals, rollback, subscribers, adjust, refund-requests, dashboard). Manual `mark-refunded` is now Super Admin only.

## Updated by the 22 Dec 2026 plan table
- Seed script now creates **Basic (Rs 29: 10 diagnoses and 20 AgroGPT per day)** and **Pro (Rs 99: 40 per day, AgroGPT full access)** as drafts. **No Premium.** Limits are per day (IST); validity is 30 days.
- Pro "full access" has a hidden safety cap (150 messages/day, 10/minute), stored in the `plan_fair_use` platform setting and not shown to farmers.
- **Free AgroGPT is still 30/day in the database.** Set it to **5** in admin AI limits before turning enforcement on (not changed in code on purpose: it would alter live behaviour).
- Not gated by the server yet, so NOT listed as plan benefits: crop-profile counts (1/3/10), severity analysis, organic/chemical guidance, history lock, personalised advisory, alerts, voice, priority processing. Each needs its own build before it may be advertised.
- Extra-diagnoses add-on: not built (the `is_addon` flag exists). With Basic at 10/day it is probably unnecessary.
- **Worst-case AI cost:** UNKNOWN. Cost per diagnosis/question is not recorded (`est_cost_*` are 0). Worst case per account per month = daily limit x 30 x unit cost: Basic 300 diagnoses, Pro 1,200 diagnoses plus up to 150 AgroGPT/day (4,500/month). Record the real unit costs in admin AI limits to see profit. Per-account daily cost alerts: NOT built.
- Questions still open for you: GST included or extra, and do you issue invoices now; confirm upgrade-credit rule, prepaid with no auto-debit, and the refund rule (current default: no refund after paid credits are used, Super Admin override with reason).
- Cashfree recurring Subscriptions (UPI AutoPay) activation: NOT verified; not built.

## Updated again (revised File 22 prompt)
- Seed now also creates a **hidden Premium draft (Rs 199, 100 diagnoses/day, full AgroGPT)**. It is not shown or sold until you un-hide it in the admin panel. The 100 is a draft number (prompt says only "higher than Pro"); change it in admin.
- **Pro diagnoses stay at 40/day.** The new prompt's table says 30 ("confirm") but its own instruction says 40 is already decided.
- Premium extras (irrigation, advanced mandi/weather, extended reports, 25 crop profiles) are not enforced by the server, so they are not listed as benefits.
- A push of this branch makes Vercel build a private preview automatically; production is not touched.
