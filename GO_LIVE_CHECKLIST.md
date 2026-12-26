# Go-live checklist: Android app and admin panel (26 Dec 2026)

**Not ready to go live.** Do the steps in order. Every production step needs your separate yes.

## A. Before anything is published
| # | Step | Who | State |
|---|------|-----|-------|
| A1 | Fix the database password in local `.env` and `backend/.env` | You | Rejected today's runs |
| A2 | Back up the live database, then restore it into an empty project to prove it works | Me after A1, you approve | Not done |
| A3 | Confirm secrets in Vercel (Cashfree, database, sign-in, mail, maps, cron) | You | Names seen on 24 Dec; values never read |
| A4 | New Google Maps key; restrict it and the Firebase app key in Google Cloud | You | Maps key reported expired |
| A5 | Cashfree dashboard: production keys, webhook URL (remove the trailing full stop), payment methods, settlement bank | You | Not checked by me |
| A6 | Publish a refund policy with your time limits | You give wording | Missing. The website page itself is outside File 28 |
| A7 | Decide on the "Pay on our website" button (separate branch) | You | Google Play may reject it |

## B. Publishing the server and admin panel
Pushing to `main` publishes straight to the live site. Read this first:
- One server serves the website too. This branch also **changes the website**: `index.html` no longer shows ready-made chat answers when AgroGPT fails.
- `vercel.json` adds jobs every 2 minutes (logistics) and every 10 minutes (Mart). The Mart job expires orders and retries failed refunds with Cashfree, which moves real money. Check for failed Mart refunds first.

| # | Step | Undo |
|---|------|------|
| B1 | Run `supabase/migrations/0029_mart_refund_approval.sql`, then `0030_data_request_without_account.sql`. Both only loosen rules and change no rows | The old code keeps working with them |
| B2 | Merge `release/file28` into `main` | Vercel: promote deployment `dpl_7DzjG9tvJzxYqZFHLjJsDAELxX5q` (commit c864b2c, live today), then revert the merge |
| B3 | Check sign-in, diagnosis, Mandi, admin login, and the error log for 30 minutes | |
| B4 | Admin settings: booking phone number; seller time limit (0 = off) | Change back in admin |

## C. Real payment
| C1 | You make the smallest real payment a plan allows, then approve its refund. Plans are Rs 29 and Rs 99; a Rs 1 test needs a Rs 1 plan that you would create and then hide | You, when you say go |

## D. Play Console
| # | Item | State |
|---|------|-------|
| D1 | Release signing key: set KEYSTORE_FILE, KEYSTORE_PASSWORD, KEY_ALIAS, KEY_PASSWORD. Use the same key as any earlier upload and keep a safe copy | Not set; the bundle build stops here |
| D2 | Build the bundle. Install Android "cmdline-tools" first (missing on this computer; likely cause of the earlier symbol-stripping error) | Not done |
| D3 | Target API level: Play requires 36 since 31 Aug 2026 | PASS (app targets 36) |
| D4 | Size | APK 15.6 to 19.6 MB, within 60 MB |
| D5 | Version: now 1.0.0 (code 1). Raise the code if anything was uploaded before | Check in Console |
| D6 | Account deletion: in-app path and web link are required | Both exist; some records are kept (PHASE_1_REPORT.md). Say so in the privacy policy |
| D7 | Data safety form. Draft list to verify: name, email, phone, location, photos, microphone, purchase history, driver documents, bank last 4 digits, app/device identifiers | You |
| D8 | Test track. A personal developer account created after 13 Nov 2023 needs 12 testers for 14 days in a row before production | You |

Sources: developer.android.com/google/play/requirements/target-sdk; support.google.com/googleplay/android-developer/answer/13327111 and /14151465 (read 26 Dec 2026).

## E. Running it
| # | Item | State |
|---|------|-------|
| E1 | Error alerts: no error tracking project exists | Not set up |
| E2 | Daily backups turned on, and who checks them | You |
| E3 | Support contact: the app shows agroai2050@gmail.com. Confirm it, add phone and hours | You |
| E4 | Staff trained: admin roles, refunds, "Delivery failed", SOS, phone booking | You |
| E5 | SMS sign-in | Waiting for DLT |
| E6 | The phone tests in PHASE_7_REPORT.md | Not run |
