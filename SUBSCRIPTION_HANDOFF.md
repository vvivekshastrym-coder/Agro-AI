# File 22 hand-off

**Secrets / env:** `CASHFREE_APP_ID`, `CASHFREE_SECRET_KEY` (already in Vercel; **rotate the production secret, it was pasted in chat**),
`CASHFREE_ENV=sandbox` (keep until approved), `CRON_SECRET` (needed for the job), optional `PUBLIC_SITE_URL`, `PLAN_ENFORCEMENT=on|off` (overrides the admin switch).
**Switches:** `plan_enforcement` (Super Admin, default OFF). In-app Buy: not built, OFF.
**Cashfree webhook:** `https://www.agroai.live/api/payments/webhook`; events PAYMENT_SUCCESS, PAYMENT_FAILED, PAYMENT_USER_DROPPED, REFUND_STATUS.
**Job:** `/api/payments/jobs/maintenance` (daily 01:00 UTC in vercel.json; Hobby cron limit. Run more often from an external scheduler with the CRON_SECRET bearer if needed).
**Order of go-live:** 1) back up DB, deploy branch (migration `subscription_v1` runs at startup); 2) run `python -m backend.scripts.seed_subscription_plans_draft`;
3) Admin reviews drafts, requests approval; Super Admin publishes; 4) sandbox test a purchase, upgrade, refund; 5) turn enforcement ON; 6) only then talk about `CASHFREE_ENV=production`.
**Admin API:** `/api/admin/subscriptions/*` (enforcement, plan-approvals, rollback, subscribers, adjust, refund-requests, dashboard). Manual `mark-refunded` is now Super Admin only.
