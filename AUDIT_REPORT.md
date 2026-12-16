# AUDIT REPORT (File 12) — Phase 1, PARTIAL. Waiting for your reply.

## FILE 10 FIX — RESULT (applied 2026-12-16, branch audit/file12, nothing deployed)
| Item | Status | Evidence |
|---|---|---|
| Safe default: Global OFF, Web preview_app_required, App full | DONE in code and migration 0027 (NOT yet applied to production; run it when you are ready) | test_logistics_default_is_closed_and_web_shows_only_the_app_card PASS |
| Truth table, all 12 combinations (global x web off/preview/full x app disabled/full), web and app | PASS | test_logistics_truth_table_every_combination |
| Web API refused with "APP_REQUIRED" even when everything is ON | PASS | test_booking_api_refuses_web_and_obeys_the_admin_switch (create and list) |
| One switch: v2 booking and /api/logistics/v2/config now also need the App Access switch | PASS | logistics core, sync and maps tests: 67 passed |
| Only the Super Admin changes modes; Admin and farmer cannot; audit stores who, when, old and new | PASS | test_logistics_mode_admin.py |
| Single click can no longer set Web to full: Global, Web (off / preview_app_required / full) and App (disabled / full) are separate dropdowns with a confirm showing old and new | DONE, admin build and typecheck pass. NOT clicked through in a browser | admin tsc and vite build clean |
| Website shows only the "Get the app" card (English and Kannada text) on all 10 pages x 2 copies; booking form, fare, trips list, driver cards removed from the markup | DONE, scan test PASS. NOT viewed in a browser | test_web_has_no_booking_ui.py (3 passed); all inline scripts still parse |
| Full backend suite | 592 passed, 1 failed (the OTP text test against your uncommitted Onboarding.tsx; already failing before) | run 2026-12-16 |

Limits, stated honestly:
- Web vs app is still decided by a header the caller sends. A script can fake it. Real protection needs ENFORCE_APP_ATTESTATION=true with Firebase App Check working in the app. I did not change that setting.
- Dead booking JavaScript functions still sit inside the page scripts (not reachable, no markup calls them). Removing them is a CHECK item for Phase 2.
- agro_mart_ordering, agro_gpt and membership_plans are still Global ON, Web full, App full by default. Not changed; needs your decision.
- Play Verified: not required for the pilot app; it only controls the store link and "Coming soon" wording on the website card.
- Commit 69439f1 also contains your own uncommitted backend work (models, main, driver_network, governance, logistics_core and others) because I staged the backend folder as a whole. It is only on the local branch audit/file12, nothing is pushed, and no work was lost.

## FILE 11 — NOT RUN (needs a running stack, a device or two phones)
Part A (Android debug build, size against 60 MB): NOT TESTED. Part B browser and app checks: NOT TESTED (only the backend and scan tests above ran). Part C booking flow (fee slabs, PINs, photos, offline sync, Kannada at 320/360/390 px): NOT TESTED beyond the existing backend tests, which pass. Part D WhatsApp: NOT BUILT. Part E two-phone checklist: NOT WRITTEN YET.

## NOT WORKING OR NOT VERIFIED
Plain language. "Not verified" means I did not run it, so it may work or not.

**Not working (found by reading code or running tests)**
1. **(FIXED in code, see File 10 result)** Website had the full logistics booking screens. index.html and its page copies contain the booking form, route calculator and trip tracking. The only guard is an optional "Get the app" dialog that lets the user through if the dialog script fails. Your rule says the website shows nothing about bookings. (Evidence: LOGISTICS_MODE_FINDINGS.md section 7.)
2. **(FIXED in code)** The admin "Logistics" switches did not control booking. Three separate switches exist (app_feature_configs, a PlatformFeature row, and booking_enabled in the logistics config). The v2 booking API checks only booking_enabled. Turning "Global" ON or OFF in the admin screen does not open or close booking. A user can see "Coming soon" while App = full because of this.
3. **(FIXED in code)** The "Switch Web Mode" button flipped Web between full and preview with one click and no confirmation,** and the audit entry stores only the new value. That is how Web can move to "full" silently. There is no App-mode control.
4. **"App only" is not secure.** The server decides web vs app from a header the caller sets. Without ENFORCE_APP_ATTESTATION=true, a script can send the header and pass. It stops the website, not a determined person.
5. **Test failure: test_otp_verification_and_linking::test_open_redirect_protection_and_frontend_bilingual_ui_contract.** It expects text such as "Verify your number - code sent via SMS" in agro-ai-app Onboarding.tsx, which you have modified and not committed. Cause unknown (the text probably changed). Not caused by my edits.
6. **Two broken test files:** test_crop_disease_intelligence_engine.py and test_mart_phase3.py fail at import ("No module named backend"), so Mart phase 3 and crop disease engine tests were not run.

**Fake data (fixed, retest NOT done in a browser)**
7. Fake auto-created drivers on quote requests: removed. Guest profile (invented phone, email, "Vivek", Mandya, Tomato): removed. Sample PIN button and demo.html: removed. Suite retest: 584 passed, 2 failed (items 5 and the test_24 which I then fixed; test_location_weather_logistics.py now 31 passed). Full suite NOT re-run after the fix.

**Not verified (not run)**
8. Every feature in Phase 1A on the website and in the app: sign-in and OTP, registration and profile, role switcher, Diagnose (3 free per day), Agro GPT, Weather, Mandi, Schemes, Reports, Carbon, Contact, About, Account, Language, membership plans, driver registration and panel, drone, notifications. No browser or device run.
9. Logistics end to end (booking, fee slabs, dispatch, PINs, photos, rating, receipt) as a flow: only the backend tests ran. The File 11 two-phone test is not run.
10. All Mart and Seller features, as buyer, seller, rider, Admin and Super Admin: only what the existing backend tests cover. Licence gate for restricted products not tested by me.
11. Kannada and English rendering, small screens, offline behaviour: NOT TESTED.
12. WhatsApp notifications: NOT BUILT (only wa.me share links exist).
13. Production database, storage buckets, production switch values and who changed Web to "full": NOT READ (no production access). Only the local SQLite copy was checked.
14. Android debug build and the 60 MB size check: NOT RUN. Web build outputs are 13 MB (dist), app 2.5 MB.
15. Admin dashboard numbers traced to queries; Mandi, weather and scheme source and date labels: NOT CHECKED.
16. Lint and typecheck: app build (tsc -b and vite) and admin build pass; backend lint NOT RUN.

**Passing (with evidence)**
- agro-ai-app build passes (tsc -b and vite build). Admin build passes.
- Backend tests: 584 passed, 2 failed, 2 files uncollectable (see above), run 2026-12-15, about 9.5 minutes.
- Search of app and admin source for sample names, plates and fixed prices: 0 hits.
- No WhatsApp or Meta token is stored in the repo or .env files.

---

Date: 2026-12-15 · Branch: audit/file12 · Rule used to tell test from real (confirmed): TEST = is_test=true, created by seed.py/demo_data.py, obviously fake phone/email, or test_users.json. Everything else is real or UNSURE and is left alone.

## What was actually done
| Step | Result | Evidence |
|---|---|---|
| Backup (local) | Done | branch audit/file12; SQLite copies in backups_audit/ (git-excluded) |
| Production DB dump | NOT DONE | needs read-only credentials; see section 6 |
| Static fake-data search (code) | Partial | grep over source, excluding node_modules/dist/android/ios/flutter_app/releases |
| Local DB check (kisanai.db, SQLite, not production) | Done | 17 users (1 admin, 16 farmers), is_test=0 for all, 0 fake-phone users; drivers/vehicles/mart_products/mart_sellers/mandi_prices = 0 rows |
| Feature check (1A), screens, storage, Android/dist grep | NOT TESTED | not run yet |

## 2. Fake-data findings
| # | Where | What | Visible where | Action |
|---|---|---|---|---|
| F1 | backend/app/routers/logistics.py (_ensure_default_drivers, called from the legacy quote route) | Created 4 fake VERIFIED online drivers (Ramesh Gowda, Mahesh Kumar, Basavaraj Patil, Shankarappa M) with invented phones 98451001xx, plates, ratings 4.7–4.9 and trip counts 76–215 on any DB that served a quote | Driver/quote results; could exist in production | REMOVED (commit fcedbeb). Quotes now return "no drivers available" honestly. Logistics and driver tests: 46 passed. |
| F2 | demo.html, public/demo.html | Whole demo UI: "Guest Demo", banner "Demo UI — connect real data sources" | /demo.html if served | CHECK: tracked in git; delete only after confirming it is not linked (not auto-removed) |
| F3 | js/pages/soil-dna.js:52-55 | "View Demo DNA Report" button and a fixed tracking timeline | Soil DNA page, if shipped | CHECK: confirm whether the page is reachable |
| F4 | index.html:4266 and the other page copies | session.method = 'Guest Demo' | session label | CHECK |
| F5 | index.html "Try Sample Serviceable PIN: 560001 / 571401" | sample PIN button in the Mart section | web Mart UI | CHECK: Mart is flag-gated; PINs are a real input, button label is fine, but verify behaviour |
| F6 | backend/app/demo_data.py (marketplace.py:73, mart.py:145) | Demo gate: only runs when ENVIRONMENT is dev/test AND ALLOW_DEMO_SEED=1 | none in prod | KEEP, but confirm ALLOW_DEMO_SEED is unset in Vercel |
Placeholders such as "you@example.com" and "e.g. Ramesh Gowda" are input hints, not data. Left alone.
Not yet searched: built dist/ and Android assets, admin dashboards (hardcoded numbers), Mandi/weather source labels, seed.py and logistics seed paths in migrations.
Fake-data hits before: 1 confirmed live source (F1). After: 0 confirmed; 5 CHECK items open.

### Update (same day, second commit)
- F2 demo.html: REMOVED (it was copied into the mobile build by scripts/prepare-mobile-dist.mjs). Restore with git revert.
- F4 guest session: REMOVED the invented phone 9876543210, email, name 'Vivek' and profile (Mandya, Tomato, 5 acres). Guest profile is now empty. Not tested in a browser (NOT TESTED).
- F5 sample PIN button: REMOVED from all pages (root and public/).
- F3 soil-dna demo report and index.modular.html: still CHECK; index.modular.html also ships in the mobile build.
- Production DB: not provided, so local DB only.

## 3. Database and storage
Local SQLite only (not production). Counts above. Production DB: NOT TESTED. Storage buckets vs records: NOT TESTED. kisanai.db has 195 tables, which are not yet matched to code.

## 4. Cleanup candidates (list only, nothing deleted)
| Item | Size | Class | Why |
|---|---|---|---|
| backend/kisanai.db.pre-purge.bak | small | CHECK | old backup, keep until the real backup exists |
| backend/agro_ai.db (0 tables), backend/kisanai.db (21 tables, 0 users) | small | CHECK | stray local DBs, probably unused |
| scratch/ (Lighthouse reports etc.) | 64 MB | SAFE | tracked or not, only reports; confirm not referenced |
| index.modular.html | – | CHECK | alternate index, verify not loaded |
| demo.html, public/demo.html | – | CHECK | see F2 |
| test_users.json | tiny | CHECK | test-account list, tracked in git; contains test data and should not ship |
| flutter_app/ | 2.0 GB | KEEP | you decided to keep the Flutter app unchanged |
| dist/, public/ | 13 MB each | KEEP | build output, used by Vercel |
| node_modules | 2.2 GB | KEEP | dependencies |
Unused dependencies, unused components, orphan assets, unmatched migrations: NOT TESTED (needs depcheck and import analysis).

## 5. Risks and gaps
- No end-to-end feature run (1A) and no Mart/Seller role testing yet.
- Production data not touched or read. Tests run in this dirty working tree (many uncommitted changes from other work).
- Two earlier test failures in test_driver_network.py did not repeat on re-run (46 passed); possibly order-dependent.
- tests/test_crop_disease_intelligence_engine.py errors at collection, both with and without my change (pre-existing).

## 6. Backup and restore steps
1. Code: `git checkout audit/file12` (backup point = the commit before fcedbeb). Undo F1: `git revert fcedbeb`.
2. Local DB: copies in backups_audit/. Restore: copy the file back over the original.
3. Production (needs your go-ahead and a read-only connection string): `pg_dump --no-owner -Fc "$DATABASE_URL_READONLY" -f agro_YYYYMMDD.dump`, then `createdb scratch && pg_restore -d scratch agro_YYYYMMDD.dump`. All audit queries run on scratch only.

## Waiting on you
Say which of these you want next: (a) give me a read-only production DB URL, or tell me to audit the local DB only; (b) approve checking and removing F2-F5; (c) continue with 1A and the rest of 1B.
