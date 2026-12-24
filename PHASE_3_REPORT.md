# Phase 3 report: logistics (PARTIAL)

Files 8, 9, 10, 14 and 24 were not available, so nothing they describe was built from guesswork. Only File 27's Phase 3 gate was checked against the code that exists. Phase 3 is **not** complete.

## NOT WORKING
- The website's "Get the app" card shows no booking phone number. No number is set anywhere in the project.
- WhatsApp status messages are not sent. The system creates a "notify manually" task for staff with the message text in Kannada and English.
- The first-3-bookings discount does not exist.
- The Google Maps key is reported expired, so farmers type the distance.
- A booking without GPS only matches drivers in the same district.
- One old test still fails: login-screen wording in the OTP area (not logistics, left alone).

## FIXED
- Farmers now see the vehicle's name instead of an internal code such as "pickup". The name comes from the vehicle list, which has one language only.
- Staff had no button to record a phone farmer's payment confirmation. Added to the booking panel.
- Money approval rule (your decision): the over-distance booking fee and seller payout approve/release are now Super Admin only. The panel also gained the form to set an over-distance fee, which it did not have.

## NOT TESTED
- Anything from Files 8, 9, 10, 14, 24: files not provided.
- The new admin panel buttons on screen: they pass the type check and build, but I did not click them.
- The vehicle name on screen or on a real phone.
- A real driver, real farmer, real phone call, real GPS or real money.
- Phone OTP sign-in: DLT pending.
- The live database.

## Gate results
| Check | Result | Evidence |
|---|---|---|
| Fee and fare calculations | PASS for existing tests; File 24's tests NOT TESTED | test_logistics_fees.py, fare formula test |
| Dispatch | PASS (local) | nearest-first waves, one driver wins, no-driver task |
| Codes | PASS (local) | driver never receives them, single use, lock after wrong tries |
| Photos | PASS (local) | trip cannot start or deliver without them |
| Status steps | PASS (local) | full trip test |
| Phone booking by staff, end to end | PASS (server test only) | test_logistics_phone_booking_e2e.py (new) |
| Website booking is app-only | PASS for blocking; FAIL for the phone number | app-only API tests; index.html card |

Full run: 704 passed, 1 failed (the OTP wording test). App and admin builds pass. Local test database only.

## Open decisions for you
1. Which phone number should the website show for booking?
2. Please paste Files 8, 9, 10, 14 and 24 so Phase 3 can be finished.

## Your manual steps
- Replace the Google Maps server key (in Vercel settings, entered by you).
- Before any future release: back up the database, then run migrations 0029 and 0030.

Nothing was deployed or pushed. No live data, keys or switches were changed.
