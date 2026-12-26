# Final status: Android app and admin panel (File 28), 26 Dec 2026

**Not ready for launch.** The work is on branch `release/file28` and is not live. Every phase is only partly complete.

## NOT WORKING
- Database backup: the password on this computer is rejected.
- SOS messages nobody.
- A loaded trip cannot be handed to another driver after a breakdown.
- Booking fee is not refunded automatically when no driver is found, and there is no deduction for cancelling after acceptance.
- No refund notices to customers, no daily check against Cashfree, no abuse flags.
- No rider system. No time limit for Mart complaints. Subscription change-of-mind rule not set.
- Account deletion keeps some records.
- No refund policy, no error alerts, no Play signing key. Maps key reported expired.
- One old backend test fails (sign-in screen wording). Lint is not clean.
- Live site still has the fault that lets a disabled account switch itself back on; the fix is on the branch.

## FIXED (on the branch only)
- Sign-in: a disabled account stays disabled.
- Payments: no database lock while waiting for Cashfree; a refund that already reached Cashfree cannot be sent twice; failed Mart refunds retry safely.
- Mart: commission reversed with refunds; seller time limit; "Delivery failed" with full refund.
- Admin: every admin action refuses visitors and farmers (checked); import box no longer pre-filled with made-up data; critical build warning cleared.
- App: "Call 112" beside SOS; booking phone button; fuller account deletion; app data left out of Android backups.
- Crop diagnosis saves the full result; live Mandi price fetch no longer crashes when its key is set.

## NOT TESTED
- Anything on a real phone, with real drivers or sellers, or with real money.
- SMS sign-in (DLT pending). Load. Live database security and indexes. Maps.
- Prompt files not provided, so their checks were not run: 5-9, 11-17, 19-21, 23-25 and the all-in-one check.

## Results
743 of 744 backend tests, 2 of 2 JavaScript tests, type checks and admin build pass. Android APK builds (18.3 MB, arm64, test-signed).

## Decisions waiting for you
1. Publish the branch? It also changes the website chat and starts two scheduled jobs (GO_LIVE_CHECKLIST.md, B).
2. Refund wording, time limits, cancel deduction, farmer no-show, change-of-mind window, GST.
3. SOS: who is messaged, and how.
4. Breakdown after loading: may staff change the driver, and what happens to the fee?
5. Driver papers: delete on account deletion even with past bookings?
6. Approvals: money only for Super Admin (current), or everything?
7. Cash-order commission: how is it collected?
8. The "Pay on our website" button.

## Tests that need your phone
The 10 steps in PHASE_7_REPORT.md.

## Confirmation
No test accounts, seeded rows or sample values were created on any live system. Nothing was deployed to production during File 28; the live version is commit c864b2c, deployed during the earlier File 27 payment fixes.
