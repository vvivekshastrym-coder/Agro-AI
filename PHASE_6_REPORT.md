# Phase 6 report (File 28: failures and real-world problems), 26 December 2026

File 25 was not available, so this matrix comes from the code and the tests, not from your file. Nothing pushed or deployed; the live database was not touched.

**Gate: NOT PASSED.** Money and safety items are still open.

## NOT WORKING
- SOS creates a staff task and alert but messages nobody.
- A loaded trip cannot be handed to another driver after a breakdown.
- No automatic booking-fee refund when no driver is found; staff get an urgent task.
- No rider system. Google Maps key reported expired.

## FIXED (on the branch, not live)
- Added a **Call 112** button beside SOS for farmers and drivers. It opens the phone dialler and needs no internet.

## NOT TESTED
- File 25. The 112 button on a real phone. Weak or no network on real devices. A real breakdown, driver or seller.

## Failure matrix
| Failure | Handled today | Money or safety still open | Evidence |
|---|---|---|---|
| Farmer taps Book twice | One booking | No | `test_failure_cases.py` |
| No driver accepts | Urgent staff task | **Yes**: fee refund is by hand | `test_logistics_core_phase1.py` |
| Two drivers accept at once | One wins | No | same |
| Driver cancels before pickup | Sent to other drivers, penalty | No | same |
| Breakdown after loading | SOS or dispute only | **Yes** | no code |
| Accident or danger | SOS, share link, now Call 112 | **Yes**: nobody is messaged | same |
| Wrong pickup or drop code | Locks, staff unlock | No | same |
| Driver loses network | Steps saved and sent later | No | same |
| Seller never accepts | Cancel and refund after the limit, once set | **Yes** until you set it | `test_mart_auto_refunds.py` |
| Delivery fails | Staff button, full refund | No | same |
| Mart refund fails | Alert, 3 retries, no double payment | No | same |
| Customer pays, app closes | Server confirms with Cashfree | No (not tried with real money) | payment tests |

## Tests
40 failure-related tests pass. The app builds; Android release 18.3 MB (arm64).

## Open decisions
1. Which phone number should staff be messaged on for an SOS, and by SMS or WhatsApp? Both need a provider set up.
2. For a breakdown after loading: may staff move the trip to a new driver, and what happens to the fee?
