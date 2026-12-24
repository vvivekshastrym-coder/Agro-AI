# Three fixes after Phase 0 (24 December 2026)

Branch `release/file27`. Not deployed, not pushed, no database change. This is not Phase 1.

## NOT WORKING
- One backend test still fails: the app login screen lacks text the test expects (sign-in area, left for the owner).
- Two moderate library advisories remain at the root (`glob`, `minimatch`).
- Database backup is still not taken.

## FIXED
| Fix | Evidence |
|---|---|
| Libraries: no critical or high advisories left (app and admin: none) | `npm audit --omit=dev` |
| Buyer reads the invoice inside the app | Opened on screen with sample data |
| Mart refunds: staff and Admin request, only the Super Admin approves or rejects. Covers refund, admin cancel, return approval and disputes | Mart tests |
| Dispute refunds on online orders called the payment gateway with the wrong arguments | Mart test with a captured payment |

Tests: 699 pass, 1 fails. App, admin and website build; app and admin type-check.

Automatic refunds are unchanged: the customer or seller cancelling, and a payment that cannot be fulfilled.

## NOT TESTED
- Approving a refund of an online payment on screen (tests only, with a stand-in gateway).
- A real Cashfree refund.
- The migration on the real Postgres database.
- The updated libraries on a real phone, including phone sign-in (Firebase version unchanged).

## Clicked through on screen (local copy, sample cash order)
Admin requests, sees no approve buttons; Super Admin rejects with a reason, then approves a second request. This exposed an older bug: after a part refund a cash order showed nothing left to refund. Fixed and tested.

## Before this is ever deployed
1. Back up the database.
2. Run `supabase/migrations/0029_mart_refund_approval.sql`. **Without it, refund requests fail.**

## Limits
- Kannada text is a draft for your review.
- A seller payout can be approved while a refund request is still waiting. Check open requests first.
- Plan and logistics refund screens were not changed (Phase 5).

## How the libraries were fixed
- `@grpc/grpc-js` pinned to a patched version by an `overrides` entry. Firebase 13 would force a Capacitor 9 upgrade.
- React Router 6 to 7 in the app; `@lovable.dev/mcp-js` to 3.x at the root.
