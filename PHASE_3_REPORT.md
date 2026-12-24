# Phase 3 report (File 28: logistics), 24 December 2026

Files 8, 9, 14 and 24 were not available. The website booking card was skipped as File 28 asks. Nothing pushed or deployed; the live database was not touched.

**Gate: partly checked, NOT PASSED.** Existing fee, fare, dispatch and phone-booking tests pass; File 24's own checks and features could not be done.

## NOT WORKING
- The first-3-bookings discount does not exist. The amount and rules are in File 24.
- WhatsApp messages are not sent. Staff get a "notify manually" task with the text in Kannada and English.
- The Google Maps key is reported expired, so farmers type the distance.
- A booking without GPS matches only drivers in the same district.
- One old backend test fails (login screen wording for OTP).

## FIXED (on the branch, not live)
- Added the booking phone number setting. The app's Transport screen shows a "Call to book" button (English and Kannada) once a number is set. The number is checked on save and changed through the approval flow.

## NOT TESTED
- Anything from Files 8, 9, 14 and 24, including File 24's fare check.
- The call button on a real phone. The Android app was not rebuilt for this change (the web build passes).
- A real driver, farmer, phone call, GPS or payment. Phone OTP: DLT pending.
- Logistics booking is switched off on the live system.

## Tests and results
| Gate point | Result | Evidence |
|---|---|---|
| Fee and fare calculations | PASS (existing tests) | `test_logistics_fees.py`, `test_logistics_core_phase1.py` |
| Dispatch, codes, photos, status steps | PASS (local) | same: nearest first, one driver wins, single-use codes, photos required |
| Staff phone booking end to end | PASS (local) | `test_logistics_phone_booking_e2e.py` |
| Booking phone setting | PASS | `test_logistics_booking_phone.py` |
| All backend tests | 729 PASS, 1 FAIL (old) | `pytest backend/tests` |

## Your steps
1. After a release, set `booking_phone` in Admin, Logistics Operations, "Dispatch and booking settings", and approve it.
2. The button appears only while booking is switched on. Say if it should show before that too.
3. Send File 24 for the discount and fare check, and File 9 for WhatsApp.
