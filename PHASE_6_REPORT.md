# Phase 6 report: failures and edge cases (PARTIAL)

File 25 was not available. The failure list below comes from reading the code, not from your file. Phase 6 is **not** complete and the gate is **not passed**: money and safety items remain open.

## NOT WORKING
1. **SOS** creates an urgent staff task and a critical alert, but nobody is messaged or called. Staff see it only if the admin panel is open.
2. **Breakdown after pickup:** no way to hand a loaded trip to another driver.
3. **Mart:** if a seller never accepts, nothing times out. The buyer can cancel and be refunded, but it is not automatic (the time limit is not set).
4. **Mart:** there is no "delivery failed" step; a shipped order stays shipped even after a refund.
5. **Logistics:** when no driver is found there is no automatic fee refund (the time limit is not set).
6. The Google Maps key is reported expired.

## FIXED (on the branch; only item 1 is meant for release now)
1. Checkout on phones showed "This content is blocked". Phones now open Cashfree as a full page instead of a frame. On branch `hotfix/payments`, waiting for your approval.
2. A double tap or resent request made two bookings. The second now returns the first (within two minutes).
3. A mart refund refused by Cashfree told nobody. It now raises a critical admin alert.
4. The jobs that move a booking to the next drivers, and release unpaid stock, were never scheduled. Now listed to run every 2 and 10 minutes (takes effect only when released).

## NOT TESTED
- Anything from File 25.
- A real payment from a phone, and Cashfree's full page with a real order.
- The scheduled jobs on the live server.
- Real devices with weak or no network, real drivers, real breakdowns.
- The live database.

## Evidence
- Release branch: 718 passed, 1 failed (old OTP wording test), before the phone checkout commit.
- Hotfix branch (live version plus the phone fix): 705 passed, 1 failed (same test).
- test_failure_cases.py (new): each fault reproduced before fixing.
- Phone-size browser click-through: Pay opens `api.cashfree.com` as a full page (invalid session used, nothing charged).

## Open decisions for you
1. Who should be messaged or called on an SOS, and how?
2. Time limits for: seller accepting, finding a driver.
3. Please paste File 25.

## Your manual steps
- After the phone fix is released, try Choose plan and Pay on your phone.
