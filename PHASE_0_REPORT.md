# Phase 0 report (File 28: app and admin panel), 24 December 2026

**Gate: NOT PASSED.** There is no verified database backup.

## NOT WORKING
- Database backup: the password in the local `.env` files is still rejected (tried again today).
- One backend test fails: the login screen lacks text that an OTP test expects.
- Play Store signing is not set up on this computer.

## FIXED
- Nothing in this phase. The working branch now includes the live payment fixes.

## NOT TESTED
- Database tables, row level security, storage, restore: no database access.
- A successful real payment.
- The APK on a real phone.
- Phone OTP: DLT pending.

## Tests and results
| Check | Result | Evidence |
|---|---|---|
| Backend tests | 720 PASS, 1 FAIL | `pytest backend/tests` from the repo root |
| App build | PASS | `npm run build` |
| Admin build and type check | PASS | `npm run build` |
| Android release build | PASS, 18.3 MB (arm64), 15.6 MB (older phones); limit 60 MB | `flutter build apk --release --split-per-abi` |
| `npm audit`, shipped packages | Admin 0, app 0, root 2 moderate | `npm audit --omit=dev` |
| `npm audit`, including build tools | 1 critical each in root, admin and app; root also 16 high | `npm audit` |
| Database backup | FAIL | password rejected |

## Can a payment be taken without server confirmation?
No, going by the code. This was read, and covered by local tests, not proven with real money.
- Plans and Mart: the server asks Cashfree for the payment, or accepts a webhook with a valid signature.
- Mart: the amount is calculated by the server, and a different paid amount is not accepted.
I do not recommend switching online payment off.

## Open decisions and your steps
1. Update the database password in your local `.env` files.
2. Send the missing prompt files: 5, 6, 8, 9, 11 to 17, 19 to 21, 23 to 25, and the all-in-one check (7 and 24 for Mart).
3. Name the real accounts for each role.
4. Give the refund time text, the windows and amounts, and the GST handling.
5. Decide whether the "Pay on our website" button goes into the Play Store build.

No test accounts or sample records were created. Nothing was deployed.
