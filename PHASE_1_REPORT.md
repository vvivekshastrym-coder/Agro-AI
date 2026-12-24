# Phase 1 report: PARTIAL (24 December 2026)

Done **without Files 5, 6, 12, 15 and 16**, from File 27's one-line descriptions, on the owner's instruction. Branch `release/file27`. Nothing deployed or pushed. The live database was not touched.

**Gate: NOT PASSED.** No backup, no data cleanup, and the detailed checklists were not available.

## NOT WORKING
- Database backup: the stored password is still rejected.
- One backend test fails (app login screen wording, sign-in area).
- Account deletion does not erase everything. It removes farms, diagnosis reports, chats, saved items and pins, and anonymises the login. Mart addresses and carts, driver applications and documents, transport bookings, seller applications and the Supabase sign-in record remain.
- A Super Admin who deletes their own account loses admin access.
- Android release build does not shrink or obfuscate code (`minifyEnabled false`).

## FIXED
| Fix | How it was checked |
|---|---|
| Delete account, privacy and terms links added to the app profile (English, Kannada) | Deleted a throwaway account on screen |
| Web deletion form failed to have anywhere to put a request for an unknown email or phone (needs migration 0030) | Test |
| Public endpoints had no request limit: deletion form, road route (paid Maps), crop identification, farm report | Test for the deletion form; others by the same code |
| Approved drivers' names were readable without signing in | Test |
| Farm report showed 29 °C, 65% and 10 km/h when weather was missing | Test |
| Website showed about 80 lines of scripted farming advice as an AI reply when the assistant was unreachable | Script syntax checked; not tried in a browser |
| Diagnosis says to ask the KVK or agriculture officer before spraying; Agro GPT screen says it can be wrong | Agro GPT text seen on screen; diagnosis text by build only |

Tests: 702 pass, 1 fails. App and website build.

## NOT TESTED
- Fake data in the live database, row level security, storage rules.
- That the web deletion form fails today on the live site: inferred from the database rules in the code.
- Google Maps key restrictions in Google Cloud. In the code the key is used only by the server, with a daily and monthly budget cap.
- Play Console items: data safety form, content rating, screenshots, account deletion URL.
- Signed release build, real phone, phone OTP (DLT pending).

## Checked and found in order
- No private keys or passwords committed. The Firebase keys in the repository are public client keys.
- Admin endpoints require an admin, apart from sign-in ones and a mandi evidence download protected by a signed token.
- Android: target SDK 36, app data backup off, unencrypted traffic blocked except to the device itself, no storage permission.

## Open, lower priority
- Dataset status endpoints and the testing APK download are public.
- The web deletion form accepts a request for anyone's email or phone: confirm identity before acting.
- `android/app/google-services.json` is tracked: restrict its key to the app in Google Cloud.

## Decisions for you
- What must account deletion erase, and what must be kept for law and accounts? Ask your accountant about orders and payments.
- Should the public testing APK download stay?

## Your steps before any deploy
1. Back up the database.
2. Run `supabase/migrations/0029_mart_refund_approval.sql` and `0030_data_request_without_account.sql`.
3. Restrict the Firebase and Maps keys in Google Cloud.
4. Review the new Kannada wording.
