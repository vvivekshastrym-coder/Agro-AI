# Phase 5 report: payments, refunds, subscriptions (PARTIAL)

Files 18, 21, 23 and 26 were not available. Payment safety was checked first. Phase 5 is **not** complete and the gate is **not passed**.

## NOT WORKING (on the live site today)
1. **Cashfree notifications are lost.** Cashfree calls `https://www.agroai.live/api/payments/webhook.` with a full stop at the end. Every call since 23 December 2026, about 4:59 pm UTC, got "404 not found" (32 calls in the last 7 days of logs, latest 24 December 05:05 UTC).
2. So a farmer who pays and does not come back to the site may not get the plan. The only other backup is a re-check once a day (01:00 UTC), and it is logging errors on many orders (21 in the last run seen).
3. A paid order earlier marked failed, expired or "problem reported" is refused by the live code (fixed on the branch, not deployed).
4. There is no refund policy page. The plans page says the policy is being finalised, and the terms page does not mention refunds.
5. The failed-payment message says any amount taken "will be refunded", but nothing refunds it automatically.
6. From the refund rules: duplicate payments are not refunded or flagged, and refund notifications from Cashfree are not processed for plans.

## FIXED (on the branch only)
- A payment Cashfree confirms now activates the plan even if the order was marked failed, expired or "problem reported". Refunded orders stay closed.
- The daily re-check no longer asks Cashfree about orders made in the other (test) mode, and logs the error number when a lookup fails.

## NOT TESTED
- Whether any farmer has actually paid without receiving a plan: I cannot see the database or the Cashfree dashboard.
- That the daily errors are old test-mode orders: this is my best explanation, not proven. Orders older than the mode label are still re-checked.
- Whether the live app id and secret belong together: the values are hidden. Settings say production, with live calls allowed.
- Real payments, real refunds, a real webhook after the address is corrected.
- Anything from Files 18, 21, 23 and 26. The full refund rules R1 to R6 were not tested path by path.
- Cashfree's current refund charges and limits (rule R1.10): not researched yet.

## Payment safety answer
The live site does **not** activate a plan without server confirmation: it asks Cashfree directly, or accepts a signed notification, and checks the amount. The risk is the opposite one: money taken and no plan.

**My recommendation:** correct the address in Cashfree now. That needs no release. Sales do not need to be switched off if you do it today; if you cannot, pause plan sales until you can.

## Also noticed
- Plans bought in test mode before going live still give access until they expire.
- Preview deployments use test keys and have no production database settings, so test payments there cannot unlock live plans.
- A second Vercel project (`api-n1s3`) fails on every deploy.

Full run: 713 passed, 1 failed (the old OTP wording test). Local test database only.

## Your manual steps
1. Cashfree dashboard (production) → Developers → Webhooks: change the address to `https://www.agroai.live/api/payments/webhook` with no full stop.
2. Cashfree dashboard → Transactions: since 23 December, check each successful payment has an active plan in the admin panel.

## Open decisions for you
1. The refund rule values marked [SET], and the refund policy text.
2. May the two payment fixes be released to the live site? It needs your approval and a database backup.
3. Please paste Files 18, 21, 23 and 26.

No payment was made. No key, switch or live setting was changed. Nothing was deployed or pushed.
