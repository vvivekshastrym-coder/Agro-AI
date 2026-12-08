# Phase 1 report: logistics core without maps or payments

Branch `feature/build-now`, 2026-12-08. Not pushed, not deployed. Built against the owner's FINAL spec
("No payment, no API"), so there are **no** map, routing, payment, WhatsApp, SMS or push stubs. The routing
stub and the "pay online" endpoint from the draft were removed.

## What was built

**Backend** (FastAPI, new `lg_*` tables, money stored in paise):
- `services/logistics_core.py`:
  - Settings, village fee lookup (exact village → district `*` → global `*`) and the fare formula (base, km slabs, load per quintal, waiting, loading and unloading, night %, rough road, toll, minimum, rounding; hidden platform fee kept internal).
  - PINs: HMAC hash plus an encrypted copy for the farmer; single use, lockout.
  - Dispatch waves, first accept wins (one conditional UPDATE), the driver simulator, rate lock, photo rules, fare recording, the driver ledger, cancellations, SOS, and in-app plus staff-task notifications with dedupe.
- `routers/logistics_v2.py` (`/api/logistics/v2`, app-only):
  - Farmer: booking, PINs, confirm rate, rate change and fare, cancel, rate, dispute, SOS, inbox.
  - Driver: online toggle, offers, trip steps, photos, offline `/driver/sync`, appeal, ledger.
  - Public share link (`/api/trip-share/{token}`): expires, shows the position rounded and labelled with its age.
- `routers/admin_logistics_v2.py` (`/api/admin/logistics/v2`, region-scoped):
  - Board, assisted booking with a consent record, typed distance, fee received with a receipt.
  - Nearby drivers (straight-line, marked approximate), assign/reassign, rate confirmed by phone, rate change (off by default).
  - Audited PIN read-out and unlock, cancel, refund recorded.
  - Tasks, disputes (staff take, mid admin resolves), balances, settlements, Super Admin-only adjustments, block/unblock.
  - Settings view, fare preview, simulator (Super Admin, never in production).
- Cron `/api/internal/logistics/tick` (Bearer `CRON_SECRET`).
- Fares, village fees and settings change only through maker-checker (`lg_fare`, `lg_village_fees`, `lg_settings`).
- Postgres migration `logistics_core_v1`: all lg_* tables, RLS on, anon/authenticated revoked.

**App** (new screens only; More screen unchanged):
- `/transport`: booking form and my bookings. It opens Coming soon while booking is off, and the cancellation rules are shown before booking.
- `/transport/:id`: fee, approximate fare, PINs, confirm rate, rate change and fare, cancel, report, rate, SOS, share link.
- `/driver`: online toggle, offers, step-by-step trip, photo compression on the phone, and the offline queue (steps and photos saved, sent later; the phone never stores PIN hashes).
- The Logistics card now opens `/transport`. Its "Soon" badge stays.

**Admin**: new "Logistics Operations" menu item (module `logistics`):
- Dispatch board and assisted booking.
- Staff tasks with "notify manually" EN+KN text.
- Disputes, driver balances and settlements.
- Fare, fee and settings editors that submit for approval.

## Evidence

| Check | Result |
|---|---|
| Full backend suite `python -m pytest backend/tests` | **PASS**: 549 passed (5 min 10 s) |
| Phase 1 tests `test_logistics_core_phase1.py` (28 tests) plus RBAC, governance, feature access and py3.12 parse, rerun after last edit | **PASS**: 58 passed |
| App `tsc --noEmit` and `npm run build` | **PASS** |
| Admin `tsc --noEmit` and `npm run build` | **PASS** (admin/dist restored, not committed) |
| After-screenshots (local backend, throwaway SQLite DB, guest) `scratch/qa/after-phase1-2026-12-08/app/` | **PASS**: More unchanged, Coming-soon redirect, form, driver-mode message, not-found |
| RLS on real Postgres | **NOT TESTED**: migration not run against Supabase (not deployed) |
| Admin page screenshot | **NOT TESTED** (build and typecheck only) |
| Real phones, offline in a village, GPS, camera | **NOT TESTED** (owner) |
| Kannada template wording | **NOT TESTED**: needs native-speaker review |

The tests cover:
- the fare formula, slabs and minimum, with the hidden platform fee never shown and the fee kept as its own line;
- no quote without a typed distance; booking gates; maker-checker;
- fee recorded with a receipt; waves (nearest first, timeout, decline, no_driver urgent task); simulator; concurrent accept (one 200, one 409);
- the driver never sees PINs; single-use PIN, lockout and unlock;
- rate lock and photos required; idempotent photos; offline sync idempotent with mismatch flagged;
- large rate difference flagged; rate change off;
- driver-collected fee ledger, overdue block and settlement; cancel refund/keep; driver cancel re-dispatches with a penalty;
- disputes; SOS; share-link expiry; block and appeal;
- assisted booking with consent and masked phone; region scoping; simulator Super Admin only; cron secret;
- every template in EN+KN; notification dedupe; app-only gate.

## Fixed while building
- The session does not autoflush, so a decline did not move the wave on. Fixed with explicit flushes, including on task and inbox dedupe.
- The Phase 1 tests would have uploaded test photos to the real Supabase storage because a local `.env` is present. They are now forced to local storage.

## Owner actions before switching booking on
1. Enter real fare rules per vehicle type and the village pre-booking fee list (Admin → Logistics Operations → Fares, fees & settings). Approve them in Approvals & Governance. Bookings are refused until fees exist.
2. Choose the pilot district(s) and set `booking_enabled` (both off now).
3. Review the Kannada notification text.
4. Set `CRON_SECRET` and add a cron for `/api/internal/logistics/tick` when deploying. Waves also move on when pages are opened.
5. Later and out of this build: maps, payment gateway, WhatsApp/SMS/push. The Rider class for Mart is in Phase 3.
