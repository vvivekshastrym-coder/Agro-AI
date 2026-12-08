# Build inspection: AgroAI_1_BUILD_NOW_NoAPI (Step 0)

Date: 8 Dec 2026 · Branch: `feature/build-now` · Nothing has been changed or deployed yet.
Before-screenshots (18 app screens as a guest, 14 website pages): `scratch/qa/before-2026-12-08/` (kept out of git).

## 1. Things in the build file that don't match the real project

| Build file says | Reality | How I'll handle it |
|---|---|---|
| TanStack Start + Supabase Edge Functions | FastAPI backend (`backend/app`) on Vercel, Supabase Postgres, React/Vite app (`agro-ai-app`), React admin (`admin/`), static website (`index.html` + `js/`) | Every "Edge Function" becomes a FastAPI endpoint. Same rules apply: server-side checks, idempotency and audit. |
| Capacitor Android app | **Two** Android shells use the same id `com.agroai.kisan`: Capacitor (`android/`) and a Flutter shell (`flutter_app/`) that bundles a copy of `agro-ai-app` | **Question 1** below: which one goes to the Play Store? |
| Website: only add "Get the app" cards | The website **Drone** view still lists operators for booking and says "Book **DGCA-approved** drone pilots" (`index.html:1796`, `:2835`). Only Logistics is gated to the app today (`js/engine/feature-access.js`). | Gate Drone (and Mart, if the website shows it) to a "Get the app" card and remove the DGCA claim. No other website change. |
| Diagnosis free limit 3/day (you confirmed) | Default is 10/day (`services/diagnosis_quota.py:17`), already shared server-side for web and app, and admin-editable | Change the default to 3; the admin setting remains. |
| Mandi: staff publish directly, only unusual prices held | Every manual price goes to `pending_verification` and waits for review (`manual_mandi_service.py:452`) | Switch to direct publish plus automatic holds and undo, as the spec says. |

**Local build risk (not in git):** `agro-ai-app/.env.local` sets `VITE_API_BASE_URL=http://localhost:8000`. A phone build made on this machine would call a server that doesn't exist on the phone. Before any release build, delete that line or override it with `https://www.agroai.live`.

## 2. What exists, feature by feature

Legend: **Done** = works and is tested · **Partial** = exists but misses spec items · **Missing** = not built.

### Phase 0
| Item | Status | What exists / what's missing |
|---|---|---|
| Admin roles and permissions | Partial | 12 admin roles plus a `DEFAULT_ROLE_PERMISSIONS` map in code (`routers/admin.py:76`). Missing: an editable permissions table, the three layers (Super/Mid/Staff) with region scope, and permission checks driven by that table. |
| Super Admin approves mid admins and staff | Partial | `request-access` → `approve` is Super-Admin-only. Missing: mid admin "propose/invite", and a block on acting before two-factor is set up. |
| Admin two-factor | Done | Mandatory authenticator code (TOTP), lockout, sessions, audit (`test_admin_hardening.py`). Passkeys are not built (optional in the spec). |
| Audit log (insert-only) | Done | `admin_audit_logs` is append-only (database triggers). |
| Maker-checker | Partial | Only some flows have it: broadcasts (submit → approve), Excel registry jobs, Mart admin, plan publish (Super Admin). Missing: one general "pending change" engine for fares, fees, role changes, blocking, deletions and thresholds. |
| Feature registry | Done | `platform_features` plus the admin Feature Control Centre, schedules and history. Missing only a `platform_scope` (both / app-only) field to drive the website cards. |
| "Get the app" cards (website) | Partial | An app-only screen exists for Logistics only. Drone (and others per your list) still need it. |
| "Coming soon" screens (app) | Partial | The More screen shows "Soon" badges (Logistics, Credit Score, Satellite Twin, Carbon Credits, Auto Insurance, Soil DNA, Farm Passport). No shared Coming-soon screen and no "Notify me" with consent. |
| AI limits | Partial | Diagnosis quota is server-side, atomic, resets at IST midnight, and is shared web/app (limit 10 → change to 3). No AgroGPT daily or hourly cap, no spend budget cap. |
| Plan and price approval framework | Partial | Plans with versions; only Super Admin can publish. Missing: draft → submit → approve flow for mid admins and staff, side-by-side diff, scheduled effective date, one-click rollback. Payments stay off. |

### Phase 1 (logistics core)
| Item | Status | What exists / what's missing |
|---|---|---|
| Driver registration (website and app, same account) | Done | `drivers.py` (profile, licence, vehicles, documents, phone OTP, consent, submit) plus admin review with expiry lists. |
| Booking | Partial | `POST /api/logistics/trips`: the farmer must pick a specific driver, and the booking needs a road route (OSRM). The fare uses constants in code. |
| Staff-assisted booking | Missing | — |
| Dispatch waves, first-accept-wins, driver simulator | Missing | Accept is a plain status update (no row lock); no waves; no simulator. |
| Pickup and drop PINs | Partial | One 6-digit `trip_pin` stored **in plain text**. Missing: separate pickup and drop PINs, hashing, single use, rate limit and lockout. |
| Rate lock | Missing | — |
| Photo proof (load and delivery) | Missing | Exists for Mart only. |
| Offline queue | Missing | — |
| Offline payment recording and driver balance ledger | Missing | A ledger exists for Mart only. |
| Cancellations with rules | Partial | A cancel endpoint with a reason; no fee, refund or reliability rules. |
| Disputes | Missing for logistics | Exists for Mart and drones. |
| Ratings | Partial | Farmer → driver only. Missing: driver → farmer and a reliability score. |
| Village pre-booking fee table, fare table, dispatch settings | Missing | Fares are constants in code (`VEHICLE_CONFIGS`, `PLATFORM_FEE`). |
| Notifications (in-app inbox and staff tasks) | Partial | Driver notifications only. No event-driven templates, no farmer inbox, no "notify manually" staff tasks. |
| Trip share link and SOS | Partial | Share token (expires 48 h after completion) and an SOS flag exist; SOS doesn't notify anyone yet. |
| App screens for booking, driver mode and trip | Missing | The app has no logistics or driver screens ("Logistics · Soon"). |

### Phases 2–4 (summary; I'll inspect in detail when each phase starts)
| Item | Status |
|---|---|
| Mandi staff upload, conflicts, freshness, history, CSV | Partial: built, but with review-first (change to direct publish plus holds and undo); monthly aggregates still to check |
| Schemes | Done on the website and backend; Missing in the app (no screen) |
| Diagnosis history | Backend `/api/diagnosis/history` exists; Missing in the app |
| About Us | Website only; Missing in the app |
| Drone marketplace | Partial: applications, documents, review, bookings, completion, disputes. Missing: UIN/pilot expiry auto-suspend, zone checks, permitted-product list, spray records, incidents |
| Machinery marketplace | Missing |
| Mart pilot | Partial/Done: Phases 1–3 built (sellers, catalogue, orders, ledger, disputes) |
| Storage abstraction | Partial: separate driver and Mart storage helpers; no single provider interface |
| Consent, deletion, export | Partial: consent endpoints, delete-account page and request, admin data-request queue; no in-app "My data" screen |
| Retention jobs | Partial: some purge code (drivers, map pins); no schedule covering every data type |
| Provider interfaces and stubs | Partial: `map_provider.py` and the MSG91/email OTP services exist; no Payment, Messaging (WhatsApp/push), Satellite or Storage interfaces, no SECRETS_NEEDED.md |

## 3. Migration risk
- New tables only for Phase 0–1 (permissions, pending changes, fare and fee tables, trip PINs, photos, ledger, notifications). Existing `logistics_trips` gets new columns, added by startup migrations the same way as today. I'll write the migrations for PostgreSQL, because one with Python 3.12-incompatible syntax silently failed in production today. A parse test now guards against that.
- The plain-text `trip_pin` column: new trips use hashed PINs; old values are wiped by the migration (there are no live trips, because logistics is "Soon").
- Website: only the Drone view and the app-only gate list change.
- App: new screens only. The changes to existing screens are new cards on More and Home (listed for your approval as I add them).

## 4. Proposed build list for Phase 0 (I start here after your OK)
1. Permissions table plus Super/Mid/Staff layers with region scope; server checks read the table; Super Admin edits it under maker-checker.
2. General maker-checker engine: pending change, diff, approve or reject with reason, scheduled effective date, rollback, audit. First users: plan and price changes, role changes, user blocking, AI limit changes.
3. Admin accounts: mid admin proposes, Super Admin activates; cannot act until two-factor is set; offboarding disables immediately.
4. Feature registry `platform_scope`, plus website "Get the app" cards for Drone (removing the "DGCA-approved" text) and any other app-only feature you name.
5. One shared "Coming soon" screen in the app (Soil DNA, Insurance, Loans, Farm Passport, Credit Score, Satellite, Carbon) with an optional "Notify me" that records consent and its timestamp.
6. AI limits: diagnosis 3/day default; AgroGPT daily and hourly caps and maximum message length; spend budget with soft cap and owner alert. All values are in admin settings.
7. Plans: draft → submit → Super Admin approves, with side-by-side diff, rollback, payments off. No plan names or prices invented.
8. Tests for all of the above, plus a before/after screenshot comparison.

## 5. Questions I need answered (the spec says to ask before building)
**Needed now (Phase 0/1):**
1. **Which Android app ships to the Play Store: the Flutter shell (`flutter_app/`) or Capacitor (`android/`)?** Both use `com.agroai.kisan`. Your earlier instruction was "Flutter, unchanged".
2. Website: which features become "Get the app" cards besides Drone (Logistics already is)? Should the Contact page's "Drone Services Partnership" enquiry stay, or move to partner registration?
3. Pilot district or town; vehicle types; fare values; the village pre-booking fee list (I'll build empty editable tables if you don't have them yet).
4. Cancellation and refund defaults (who keeps the pre-booking fee when the farmer or driver cancels, or on a no-show).
5. May a trip proceed when a pickup was confirmed offline but not yet synced? May providers work offline?
6. Are drivers paid for the distance to the pickup? May staff change a locked rate, and by how much at most?

**Later phases (no need to answer now):** Mart launch categories; mandi hold thresholds, stale cutoff and anonymous price access; satellite source, budget, crops and minimum farm size; map providers to compare.
