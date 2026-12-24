# Phase 1 report (File 28: app and admin panel), 24 December 2026

Done without Files 5, 6, 12, 15 and 16. Not pushed or deployed. The live database was not touched.

**Gate: NOT PASSED.** No backup, so no data cleanup; the detailed checklists were not available.

## NOT WORKING
- Database backup: password rejected (Phase 0).
- Account deletion still keeps: orders, bookings, payments and ledger rows (history); phone-booking consent records; driver papers for a driver who has bookings or ledger entries; seller applications and their documents; transport company applications; the Supabase sign-in record.
- One old backend test fails (login screen wording for OTP).
- Play Store signing is not set up on this computer.

## FIXED (on the branch, not live)
- Account deletion now also erases saved addresses, cart, AI location context, app profile, waiting-list phone numbers, sessions, and driver application and documents (when the driver has no bookings or ledger entries). Server change: it reaches farmers only after a release.
- The Super Admin can no longer delete their own account from the app by mistake.
- The admin import box filled itself with made-up prices, names and phone numbers. It now shows column headings only.
- The app's data is no longer included in Android backups.

## NOT TESTED
- Fake data in the live database, row level security, storage rules.
- Deletion against the live Postgres database (tested on the local test database).
- The APK and the delete-account link on a real phone.
- Restrictions on the Firebase key in the app and on the server's Maps key (Google Cloud).
- Phone OTP: DLT pending.

## Tests and results
| Check | Result | Evidence |
|---|---|---|
| Backend tests | 723 PASS, 1 FAIL (old) | `pytest backend/tests` |
| New deletion tests | PASS; the first two failed before the fix | `test_account_deletion_completeness.py` |
| Admin build | PASS | `npm run build` |
| Android release build | PASS, 18.2 MB (arm64) | `flutter build apk --release --split-per-abi` |
| Diagnosis safety text (English, Kannada) and Agro GPT warning | PASS in code; not seen on a phone | `Diagnose.tsx`, `AgroGPT.tsx` |
| Secret keys in app or admin source | None found by pattern search; the Firebase client key is public by design; the Maps key is used by the server only | source search |

## Play Store items still open
Release signing, data safety form, test track, and the decision on the "Pay on our website" button.

## Open decisions and your steps
1. Should driver papers be deleted even when the driver has bookings? How long must they be kept?
2. In Google Cloud, restrict the Firebase key to the app and replace the expired Maps key.
3. Fix the database password so a backup and the data cleanup can be done.
