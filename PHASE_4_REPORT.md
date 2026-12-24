# Phase 4 report (File 28: Mart and seller), 24 December 2026

Files 7 and 24 were not available. As agreed, only the seller order flow and the commission records were checked. Nothing pushed or deployed; the live database was not touched.

**Gate: NOT PASSED.**

## NOT WORKING
- There is no rider system: no sign-up, job offers or first-accept-wins assignment.
- Cash orders: the seller keeps the cash, and nothing records the commission the seller owes Agro AI.
- A seller who never accepts is not timed out, and there is no "delivery failed" step (both are in the refund rules; due in Phase 5).
- Earlier File 7 work is still uncommitted on `feature/mart-seller` and is not on this branch.
- One old backend test fails (login screen wording for OTP).

## FIXED (on the branch, not live)
- On a part refund the seller lost the whole refund while Agro AI kept the full commission. The commission is now reversed in proportion, rounded to the nearest paisa. A full refund leaves no commission.

## NOT TESTED
- Files 7 and 24. Real Cashfree split payment and how a refund is divided there.
- Payout lines already on the live database: a line is recalculated only when it is next refreshed, and released lines are never rewritten.
- A real seller or buyer, real money, a real phone.

## Tests and results
| Gate point | Result | Evidence |
|---|---|---|
| Order to delivery (seller courier delivery) | PASS (local) | `test_mart_phase2.py` |
| First-accept-wins rider assignment | FAIL: does not exist | no rider code |
| Commission and ledger lines | FIXED for online part and full refunds; cash commission still not recorded | `test_mart_phase3.py`, `test_mart_payout_rules.py` |
| All backend tests | 733 PASS, 1 FAIL (old) | `pytest backend/tests` |

## Open decisions
1. Should cash-order commission be taken from the seller's later online payouts, or collected separately?
2. Do you want a rider system? It needs File 24 Part 3.
