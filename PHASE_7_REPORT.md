# Phase 7 report: full test (PARTIAL)

Files 19, 11, 13 and 17 were not available, so their checklists were not run. Phase 7 is **not** complete and the gate is **not passed**.

## NOT WORKING
1. Your phone shows "account disabled". Cause not proven: the live logs for the last 12 hours show no restore from the admin panel, so the account on the phone is probably a different, still-disabled one.
2. One old test fails (login-screen wording for OTP).
3. The website has no refund policy page (`/refund-policy` returns 404).
4. Daily payment check: 21 Cashfree lookup errors at 6:30am on 24 Dec, from before today's fix. Not yet re-checked.
5. One database timeout on a payment record (23 Dec, 10:33pm IST), seen once.
6. Open items from the Phase 3 to 6 reports are still open.

## FIXED (on the branch, not live)
1. A banned or disabled account switched itself back on after a one-time-code sign-in. It now stays off. **The live site still has this fault.**

## NOT TESTED
- Files 19, 11, 13, 17.
- OTP sign-in by SMS: DLT pending.
- Real payment on a phone, driver flow with a real driver, seller flow with a real seller.
- Load tests (never run against live; a local copy would not reflect the live database).
- Database advisors and RLS on the live database (that project is not visible to my tools).
- Error tracking review (Sentry), lint (no lint script), Android app on a real phone.

## Evidence
- Backend tests: 720 passed, 1 failed (item 2).
- App and admin builds with type checks passed. Guest session test 2/2. Flutter tests passed.
- Android release build: 18.2 MB (arm64), 15.6 MB (older phones). Limit 60 MB.
- `npm audit`: app 0, admin 0, root 2 moderate.
- Live pages: 17 checked returned 200; `/refund-policy` 404.

## Phone tests to run together
1. Plans: Choose plan, Pay. Cashfree should fill the screen. Pay only if you mean to.
2. After a payment: the plan shows as active and appears in payment history.
3. Book transport in the app; an approved driver accepts; you see the status change.
4. Driver: trip start to delivery.
5. Mart seller: see an order and accept it (ordering must be switched on by you first).
6. Switch to Kannada and repeat 1 and 3.

## Open decisions for you
1. Release the sign-in fix to the live site?
2. Please paste Files 19, 11, 13, 17.

## Your manual steps
- Restore your phone's account in the admin panel (User Directory).
