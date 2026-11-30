# Driver Partner Network — Phase 1

Drivers register on **agroai.live/drive**. The same page runs inside the Capacitor app. Agro AI staff verify every document and vehicle before a driver can ever receive a trip. Farmers on the website see an install gate ("Booking transport is available in the Agro AI app") with a notify-me list.

Phase 1 has **no maps, no live booking, no fares and no payouts**. Phase 2 plugs into the placeholders listed under [Stubbed for Phase 2](#stubbed-for-phase-2).

> **Stack note.** The brief described React/TanStack and Supabase Edge Functions. This repo is FastAPI + static HTML + the Vite admin app, so the "Edge Functions / RPCs" are FastAPI routes with server-side role checks (agreed 2026-11-30). Supabase still provides Postgres (RLS + column grants) and private Storage.

## Where things are

| Piece | Location |
|---|---|
| Driver & public API (`/api/drivers/*`) | [backend/app/routers/drivers.py](backend/app/routers/drivers.py) |
| Admin API (`/api/admin/drivers/*`) and the daily job | [backend/app/routers/admin_drivers.py](backend/app/routers/admin_drivers.py) |
| Rules: checklist, duplicates, lookups, audit | [backend/app/services/driver_network.py](backend/app/services/driver_network.py) |
| Validators (vehicle number, licence, PIN, phone, IFSC/UPI, dates) | [backend/app/services/driver_validators.py](backend/app/services/driver_validators.py) |
| Private document storage, magic bytes, EXIF/GPS stripping | [backend/app/services/driver_storage.py](backend/app/services/driver_storage.py) |
| Map extension point (`MapProvider`, `NoopMapProvider`) | [backend/app/services/map_provider.py](backend/app/services/map_provider.py) |
| Database, RLS, bucket and seeds | [supabase/migrations/0011_driver_network.sql](supabase/migrations/0011_driver_network.sql) |
| Website page (landing, wizard, status) | [drive.html](drive.html), [js/driver/driver-app.js](js/driver/driver-app.js), [js/driver/i18n-en.js](js/driver/i18n-en.js) |
| Farmer booking gate on the website | [js/engine/feature-access.js](js/engine/feature-access.js) |
| Admin console page | [admin/src/pages/DriverApplications.tsx](admin/src/pages/DriverApplications.tsx) |
| Tests | [backend/tests/test_driver_network.py](backend/tests/test_driver_network.py), [scripts/e2e/drive_e2e.py](scripts/e2e/drive_e2e.py) |

## Driver flow

1. Open `/drive`, read what's needed, then tap **Register as a driver**.
2. Sign in with phone OTP. Google sign-in on agroai.live also works; Google users verify their phone inside the wizard. An existing farmer account becomes farmer *and* driver; there is no second account.
3. Complete the wizard. Each step saves as a draft when you press Next or Back, and the driver can leave and return.
   1. **Personal:** name, OTP-verified phone, date of birth (18 or older), photo, address, state, district, PIN, languages, experience.
   2. **Licence:** number, class (LMV/HMV/MCWG/TRANS), expiry, photos of front and back.
   3. **Vehicles:** one or more. For each: type, registration number (normalised, e.g. `KA11AB1234`), make/model, year, capacity, body type, refrigeration, RC, insurance and expiry, fitness and permit when the type needs them, and front and side photos.
   4. **Service area & goods:** states, districts and PIN codes, intercity, max km; goods types. A disabled "Pin on map — coming soon" block sits here.
   5. **Identity & payout:** a masked Aadhaar copy (first 8 digits covered) **or** the last 4 digits; PAN optional; UPI **or** IFSC plus account last 4; bank proof optional.
   6. **Review & consent:** server-computed list of anything missing, then four consents (truth, terms, privacy/data use, background check) with the consent version. **Submit.**
4. The status page shows the badge, the message from Agro AI, a checklist with rejection reasons, history and updates. It also offers **Fix and resubmit**, **Withdraw**, **Delete my driver data** and a link to full account deletion.

## Status diagram

```
draft → submitted → under_review → approved ⇄ suspended
            │             │
            ├─────────────┴→ needs_info → (driver fixes) → submitted
            └─────────────┬→ rejected   → (driver fixes) → submitted
```

| From | Action (who) | To | Reason required |
|---|---|---|---|
| draft, needs_info, rejected | submit (driver) | submitted | — |
| submitted, under_review, needs_info | withdraw (driver) | draft | — |
| submitted | start_review (reviewer) | under_review | — |
| submitted, under_review | approve (reviewer) | approved | — (checklist instead) |
| submitted, under_review | needs_info (reviewer **or support**) | needs_info | ✔ shown to driver |
| submitted, under_review, needs_info | reject (reviewer) | rejected | ✔ shown to driver |
| approved | suspend (reviewer) | suspended | ✔ shown to driver |
| suspended | reinstate (reviewer) | approved | — |
| approved | daily expiry job (system) | needs_info, forced offline | auto: lists what expired |

- **Editable** in `draft`, `needs_info` and `rejected`.
- **Locked** while `submitted` or `under_review`. The driver can withdraw back to draft.
- **Identity fields** (name, date of birth, licence number, phone) are locked after the first submission. A correction goes through support.
- **Only `approved` drivers** can ever be online. `driver_availability.is_online` is forced off on any other status.

## Who can do what

| | Driver (own rows) | `support_agent` | `admin` / `supervisor` / `super_admin` |
|---|---|---|---|
| Read the application | own only | all | all |
| Edit details or upload | while editable | — | — |
| Request more info (`needs_info`) | — | ✔ | ✔ |
| Start review, approve, reject, suspend, reinstate | — | — | ✔ |
| Verify or reject a document or vehicle | — | — | ✔ |
| Open a document (5-minute signed link, audit-logged) | own | ✔ | ✔ |
| Internal notes and risk flags | never returned | ✔ | ✔ |
| Waitlist CSV, booking switch, vehicle types | — | — | `admin` / `super_admin` |

**Approve** is refused unless all of the following hold:
- all 8 checklist items are ticked;
- every required document is verified;
- at least one vehicle is verified;
- licence and insurance are not expired;
- any duplicate or restricted-goods warnings have been acknowledged.

Every decision, document view, note, export and settings change is written to `admin_audit_logs`, which is insert-only in Postgres.

## Required documents

| Document | When |
|---|---|
| Driver photo | always |
| Driving licence: front and back | always |
| RC | each vehicle |
| Insurance (with expiry) | each vehicle |
| Fitness certificate | vehicle types marked "requires fitness" (all goods vehicles except bike and tractor-trolley by default) |
| Permit | vehicle types marked "requires permit" (same default) |
| Vehicle photo: front and side | each vehicle |
| Masked Aadhaar copy **or** Aadhaar last 4 | always (one of them) |
| PAN, bank passbook or cheque, police verification | optional |

Upload rules:
- Only JPG, PNG, WebP or PDF up to **5 MB**. Type is checked by **content (magic bytes)**, not by file extension.
- Images are re-encoded, which strips **all EXIF including GPS**.
- PDFs containing JavaScript, launch actions, embedded files or rich media are refused.
- Files go to the **private** bucket `driver-docs` at `{user_id}/{doc_type}/{uuid}.{ext}`.
- Files are opened only through short-lived signed links. On local or dev storage, the file is served with `Content-Security-Policy: sandbox` and `nosniff`.

**Never stored:** a full Aadhaar number or a full bank account number. Only the last 4 digits are kept (decision 2026-11-30).

## Duplicate guard

When a driver submits, the server flags (and does not silently reject) any of these:
- the same licence number on another driver;
- the same phone on another driver;
- the same vehicle number on another driver;
- restricted goods (`agrochemicals`).

Flags are visible only to staff, and approval requires acknowledging them.

## How to add a vehicle type

- **Admin console:** Driver Applications → **Settings** → Vehicle types → enter a key (e.g. `container_truck`) and a label, tick whether it needs fitness and permit → **Add / update type**. Use the same form with an existing key to rename it or change its requirements.
- **API:** `PUT /api/admin/drivers/vehicle-types` with `{key, label, requires_fitness, requires_permit, sort_order, is_active}`. Set `is_active: false` to hide a type from new registrations.

Goods types, states and languages are constants in `driver_network.py`; adding one is a code change.

## How to flip `logistics_booking_enabled`

- **Admin console:** Driver Applications → **Settings** → tick **logistics_booking_enabled**, paste the Play Store link → **Save**. The change is audit-logged and needs no deploy.
- **API:** `PUT /api/admin/drivers/settings` with `{"logistics_booking_enabled": true, "play_store_url": "https://play.google.com/store/apps/details?id=com.agroai.kisan"}`.

Effects:
- **Website:** always shows the install gate. The **Get the app** button appears only once a `https://play.google.com/` link is saved.
- **App:** the booking screens render only when the switch is **on**. While it is off, the app also shows the gate.
- `GET /api/drivers/config` exposes the current values to both clients.

## Reusing the screens in the Capacitor app

`/drive` is framework-free, so the app can load it unchanged:
- open `https://www.agroai.live/drive` in the app WebView or in-app browser; or
- bundle `drive.html` and `js/driver/` and set `window.AGRO_API_BASE = 'https://www.agroai.live'`.

When `window.Capacitor.Plugins.Camera` exists, every upload row shows **Take photo** (native camera). On the web it uses the file picker.

## Languages

English ships first (decision 2026-11-30). All wizard strings live in `js/driver/i18n-en.js`. To add Kannada:
1. Copy that file to `i18n-kn.js` and translate the values (keep the keys and `{placeholders}`).
2. Load it after the English file and call `AgroDriverI18n.use('kn')`.

Have a native speaker review the translations.

## Stubbed for Phase 2

- `driver_availability` (online flag, last seen, last lat/lng) exists. Nothing sets it online yet, and only approved drivers ever may.
- `MapProvider` with `NoopMapProvider`, which always returns "Maps are coming soon". Plug Google Maps in at `get_map_provider()`.
- Trips, fare quotes, payouts and live tracking were not built. The legacy logistics module (`/api/logistics`) is unchanged.
- **SMS/WhatsApp status messages are not sent.** Decisions create **in-app notifications only** (the API returns `"notification": "in_app_only"`). OTP SMS uses the existing provider.

## MANUAL STEPS

**Supabase**
1. Resume the project, then apply migrations **0010** (security RLS) and **0011** (this feature), in order. 0011 creates the private `driver-docs` bucket (5 MB, image/PDF only) and its policies.
2. Check Storage → `driver-docs` shows **Private**.
3. Confirm the Advisor reports no RLS warnings for the new tables.

**Vercel (Production and Preview)**
1. Set `SUPABASE_URL` and `SUPABASE_SECRET_KEY` (or `SUPABASE_SERVICE_ROLE_KEY`). These are **server-only**. Without them, document uploads on Vercel return "temporarily unavailable" on purpose, because the filesystem there is not durable or private.
2. Set `CRON_SECRET` to a random value of at least 32 characters. The daily expiry job (`vercel.json` → `crons`, 06:00 IST) is refused without it.
3. Optionally set `PLAY_STORE_URL`. The admin Settings value overrides it.
4. Set `ADMIN_MFA_REQUIRED=true` once staff have TOTP enrolled. **Admin MFA is not enforced until you do.**

**Before deploying**
1. Rebuild the admin console (`cd admin && npm run build`).
2. Run `node scripts/prepare-mobile-dist.mjs` so `public/admin` and `public/` include the new page. Built assets are not committed with this feature.

**SMS / WhatsApp:** to send status changes by SMS/WhatsApp, choose a provider. The hook point is `notify()` in `driver_network.py`.

**Play Store:** paste the live link into admin Settings when the app is published.

**Legal (yours to decide)**
- Driver agreement and terms (`/terms` is generic today).
- DPDP consent wording.
- Background-verification process.
- Motor Vehicle Aggregator Guidelines and state rules.
- Liability for damaged produce.

The consent version is `2026-11-30`. Bump `CONSENT_VERSION` when the wording changes; drivers must then re-consent before submitting.

## Open decisions

1. **States:** open to all Indian states, or only some first? (Currently open to all.)
2. **Registration fee or deposit:** none built.
3. **KYC:** manual admin verification now; a paid KYC provider later?
4. **Who verifies, and the turnaround?** The SLA badge flags anything waiting more than 48 hours.
5. **The WIP partner portal:** `/logistics/driver-registration` (your uncommitted `logistics-driver-registration.html` + `logistics_partners.py`) still has its own *individual driver* form. It stores raw `bank_details` and accepts anonymous submissions. Retire that half in favour of `/drive` and keep only the transport-company part, or merge companies into this model?

## Verification (what was actually run)

**`pytest backend/tests`: 329 passed** in this working copy, and **327 passed** on the committed tree alone (a clean worktree, without your WIP). Of these, 31 are new driver-network tests:
- validators;
- EXIF/GPS stripping;
- spoofed and active-PDF rejection;
- unauthenticated access gets 401;
- driver A cannot open driver B's files;
- a driver cannot reach admin endpoints;
- support can request info but cannot approve;
- the approval gates;
- duplicates are flagged, not blocked;
- the 5-per-day submit limit and the under-18 block;
- waitlist, CSV and booking switch;
- cron secret;
- self-service deletion.

**Browser E2E** (Chrome headless, 360 px, `scripts/e2e/drive_e2e.py`): landing with no horizontal scroll → six-step wizard with real uploads → submit → admin approval → driver sees Approved → farmer sees the install gate with no Play link while it's unset → notify-me lands in the waitlist CSV. No JS errors from these scripts.

**Admin console E2E** (Chrome, 1280 px): queue → open → restricted-goods warning → start review → verify every document → approve vehicle → tick checklist → approve. The audit log records the checklist.

**Not run:**
- Migration 0011 against a live Postgres. It was syntax-checked with the PostgreSQL parser (`pglast`), and its columns match the ORM exactly.
- Supabase Storage uploads and signed URLs (the project is paused). Only the local private-storage backend was exercised.
- The Capacitor camera path, which needs a device.
