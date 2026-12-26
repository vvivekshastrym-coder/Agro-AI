# Phase 5 report (File 28: payments, refunds, subscriptions), 26 December 2026

Files 21 and 23 were not available. File 22 is on the computer; the subscription rules in R5 were not re-worked in this pass. Nothing pushed or deployed; the live database and Cashfree were not touched.

**Gate: NOT PASSED.** No real payment or sandbox run, and several rules are not built.

## NOT WORKING
- No automatic booking-fee refund when no driver is found, and no cancel-after-accept deduction.
- No refund notice to the customer by WhatsApp or push.
- No daily reconciliation report against Cashfree, and no abuse flags (many requests, large amounts).
- Subscription change-of-mind rule is not set or enforced.
- No "report within the window with photos" time limit for Mart complaints.
- One old backend test fails (login screen wording for OTP).

## FIXED (on the branch, not live)
- A failed Mart refund that had in fact reached Cashfree could be refunded a second time by hand. Cashfree is now asked first, and every refund request carries an idempotency key (this also covers plan refunds, which use the same function).
- Failed Mart refunds are retried up to 3 times by the 10-minute job, never without first checking Cashfree.
- A successful refund notice for a "failed" refund now updates the paid and refunded amounts.

## Added (on the branch, not live)
- Seller time limit: the Super Admin sets hours; 0 (the default) means off. When it is first switched on, orders already older than the limit are cancelled too.
- "Delivery failed" button for shipped orders: cancels and refunds in full at once. Admin, Supervisor and support staff can use it.

## NOT TESTED
- Real Cashfree refunds, idempotency replay and webhooks; the scheduled job on the live server.
- The new admin controls on screen (they build).
- Files 21 and 23.

## Tests and results
| Check | Result | Evidence |
|---|---|---|
| New refund tests (with a stand-in for Cashfree) | 7 PASS; all 7 failed before the change | `test_mart_auto_refunds.py` |
| All backend tests | 740 PASS, 1 FAIL (old) | `pytest backend/tests` |
| Admin build | PASS | `npm run build` |

## Cashfree's documented refund rules (rule R1.10)
Read from docs.cashfree.com on 26 December 2026.
- Refunds only within 6 months of the payment. Partial and several refunds are allowed up to the amount paid; some payment methods do not allow partial refunds (not named).
- Retry safely with the `x-idempotency-key` header.
- Instant refunds (UPI only) carry a fee; the amount is not published on the pages read. No fee is stated for standard refunds.
- Time to reach the customer: one page says 7 to 10 business days, another 5 to 7. Use your own wording for the policy text.
Sources: /docs/api-reference/payments/latest/refunds/create, /docs/payments/manage/refunds/overview.md, /docs/payments/manage/refunds/instant-refunds.md

## Your steps
1. After a release, set the seller time limit in Admin, Mart, Settings.
2. Ask Cashfree what a standard refund costs on your account.
3. Give the refund time wording, the cancel-after-accept deduction, the farmer no-show rule, the subscription change-of-mind window and GST handling.
