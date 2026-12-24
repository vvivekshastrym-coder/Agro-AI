# Phase 4 report: mart and seller (PARTIAL)

File 7 and File 24 were not available. Only File 27's Phase 4 gate was checked against the code on the release branch. Phase 4 is **not** complete and the gate is **not passed**.

## NOT WORKING
- There is no rider system: no rider sign-up, no job offers, no first-accept-wins assignment. "Delivery" today means the seller ships and enters a courier and tracking number.
- Cash orders: the seller keeps all the cash, and nothing records that the seller owes Agro AI the commission.
- Your earlier File 7 work (category tiers, FSSAI gate, stricter approvals) is saved only as uncommitted files on `feature/mart-seller`, which is far behind. It is not on the release branch.
- One old test still fails: login-screen wording in the OTP area (not mart, left alone).

## FIXED
Four payout faults, each reproduced by a test before fixing:
1. A refund after delivery did not lower the seller's payout.
2. A fully refunded order could still be approved for payout.
3. A cash order could be held, then approved and paid out, although the seller already had the cash.
4. An undelivered order could be held, then approved and paid out.

Also: a payout can no longer be approved while a refund request is waiting. A released payout's amounts are no longer rewritten by later refunds. The payout screen now warns not to send a bank transfer for online orders.

## NOT TESTED
- Anything from Files 7 and 24: not provided.
- Real Cashfree split payment, and how a refund is divided between you and the seller. The refund request sent to Cashfree does not say how to divide it. This belongs to Phase 5.
- The warning text on screen, a real phone, a real seller or buyer, real money.
- The live database.

## Gate results
| Check | Result | Evidence |
|---|---|---|
| Order to delivery | PASS (server tests, local) for seller courier delivery | test_mart_phase2.py, seller order screen (commit 72eb28c) |
| First-accept-wins rider assignment | FAIL: does not exist | no rider code in the mart |
| Commission and ledger lines | FIXED for payouts; FAIL for cash-order commission | test_mart_payout_rules.py (new) |

Full run: 708 passed, 1 failed (the OTP wording test). Admin build passes. Local test database only.

## Open decisions for you
1. **Part refunds:** Agro AI currently keeps the full commission and the whole refund comes out of the seller's share. Keep that?
2. **Online payouts:** Cashfree pays the seller automatically through the split. Should "Release" only record Cashfree's transfer, or do you want to hold the money and pay sellers yourself?
3. **Cash-order commission:** how should sellers pay it to you?
4. Please paste Files 7 and 24 to build the rider flow. Should the saved File 7 work be brought onto the release branch? It makes some non-money approvals Super Admin only, which differs from your newer "only money approvals" rule.

## Your manual steps
- None new. Before any future release: back up the database, then run migrations 0029 and 0030.

Mart ordering was not switched on. Nothing was deployed or pushed. No live data, keys or switches were changed.
