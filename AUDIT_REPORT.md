# AUDIT REPORT (File 12) — PARTIAL, Phase 1 in progress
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
