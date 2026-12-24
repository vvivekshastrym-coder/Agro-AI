# Phase 2 report (File 28: admin and staff operations), 24 December 2026

Done without Files 19 and 20, against File 28's three gate points. The live database was not touched. Nothing pushed or deployed.

**Gate: the three checks pass on a local test database. Not checked on the live system or a real phone.**

## NOT WORKING
- One old backend test fails (login screen wording for OTP).
- Database backup still missing (Phase 0).

## FIXED
- Nothing needed fixing. Added a permanent test that calls every admin address as a signed-out caller and as a farmer.

## NOT TESTED
- The admin-role checklist in File 19 (file not provided).
- Real staff accounts and their district limits on the live database.
- The app's Mandi screen on a real phone.
- PDF reading on a real rate sheet.

## Tests and results
| Gate point | Result | Evidence |
|---|---|---|
| Roles enforced on the server | PASS | `test_admin_route_sweep.py`: every admin operation refuses signed-out and farmer callers. Sign-in, two-step verification, sign-out, access request and the signed evidence link are open by design. Mandi role tests (staff, Admin, Super Admin, market limits) pass |
| Prices updated in admin appear in the app | PASS (server) | The app reads `/api/markets/live/*` and checks for a change every 30 s; tests show a saved or withdrawn price moves the change token. Seen on screen in the earlier File 27 pass |
| Audit log | PASS | Price writes are logged; editing or deleting a log entry is refused and recorded |
| CSV and PDF upload in admin | PASS (server tests, screens present) | `MandiPublishPanel.tsx`, `MandiLivePrices.tsx` |

## Open decision
File 28 says "only the Super Admin approves". Your earlier decision the same day was that only **money** approvals are Super Admin only. I kept that. Driver, seller and product approvals can still be done by Admin and some reviewer roles.

## Your steps
Publish one real Mandi price from the admin panel and check it appears on your phone within about 30 seconds. This needs no release: the feature is already live.
