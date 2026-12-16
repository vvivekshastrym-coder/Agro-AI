# LOGISTICS MODE FINDINGS (File 10, Step 0 — read-only, nothing changed)
Source: code reading plus the LOCAL SQLite copy. The production switch values and history were NOT READ (no production access).

## 1. Where the mode is stored and read
- Table `app_feature_configs` (model backend/app/database/models.py:3402; migration supabase/migrations/0015). Columns: feature_key, enabled_globally, web_mode (full | preview_app_required), app_mode (full | disabled), play_listing_verified, play_store_url, android_package_id, updated_by.
- Defaults seeded by `ensure_phase_a_schema` (services/security_rate_limiter.py:27): logistics_booking = Global ON, Web preview_app_required, App full. Others (agro_mart_ordering, agro_gpt, membership_plans) = Global ON, Web full, App full. Local DB matches these defaults.
- Read by: services/app_access_service.py `evaluate_feature_access`; routers/app_access.py (public status for web/app); routers/logistics.py lines 405 and 542 (legacy booking, uses the client-sent header X-Client-Platform); website js/engine/app-access-dialog.js; admin LogisticsMapsAdmin.tsx; routers/mart_v1.py (platform).
- Written only by routers/admin_logistics_maps.py `POST /features/{key}` (Super Admin only, audit action app_feature_config_updated).

## 2. THREE other independent switches also gate logistics
1. `PlatformFeature` row "logistics_booking" (services/driver_network.py:30, toggled via governance request, governance.py:753).
2. Logistics core config `booking_enabled` (services/logistics_core.py:36, default False). The v2 routes (routers/logistics_v2.py:246) check THIS one, not app_feature_configs.
3. Path middleware: every /api/logistics/* path is "app only" unless on an allow-list (auth/feature_access.py).
So the admin screen "Logistics Maps, App Access & API Security" does not control the v2 booking APIs. Turning "Global" ON or OFF there does not by itself open or close v2 booking.

## 3. How the values combine (as coded, app_access_service.py)
| Global | Platform | Web / App mode | Result |
|---|---|---|---|
| OFF | any | any | not allowed, "disabled by Super Admin"; coming_soon = NOT play_listing_verified (so "Coming soon" shows while Play Verified = No) |
| ON | app (android/ios/capacitor) | App full | allowed |
| ON | app | App disabled | not allowed |
| ON | web | Web preview_app_required | not allowed, "available in the Android app" (coming_soon true while Play Verified = No, so the card says "Coming soon", not a store link) |
| ON | web | Web full | allowed |
Note the schema allows app_mode "disabled", not "off". Your wording (off) maps to "disabled".

## 4. The Web button
The admin page (LogisticsMapsAdmin.tsx:107-118) has "Toggle Global" and "Switch Web Mode" (the label you wrote, "Toggle GlobalSwitch Web Mode", is those two buttons side by side). "Switch Web Mode" is a two-state flip: full becomes preview_app_required and the reverse, with no confirmation. One click therefore moves Web to full. There is no app-mode control in the UI. The audit entry records only the new value (details = body), not the old value, and the UI gives no history view.
Why Web changed from preview_app_required to full: it can only be a Super Admin click on that button (or a direct API call by a Super Admin). Who and when: NOT VERIFIED. The local audit table has no such row, and the production audit log was not read.

## 5. Play Verified
`play_listing_verified` only decides whether the web card shows a Play Store link and whether the text says "Coming soon". It does NOT gate the app: for app clients, `allowed = (app_mode == "full")` regardless of Play Verified. So a test APK outside Google Play gets "full" without it. Turning it ON with an unset store URL does nothing; turning it ON with a real URL makes the web card show the store link. Risk of ON before the listing is live: users are sent to a page that does not exist.

## 6. Why the app can show "Coming soon" while App = full
Most likely causes (not proven against production):
(a) Global is OFF in app_feature_configs: the response says coming_soon because Play Verified is No.
(b) The v2 config `booking_enabled` is False (default) or the district is not in pilot_districts: the app's booking screens then show the closed state although App mode is full.
(c) The PlatformFeature "logistics_booking" row is disabled.
(d) An old app build that reads a different flag.
The screen you saw (Global OFF, Web full, App full) fits (a).

## 7. Can the website reach booking directly? YES, partly
- Server: /api/logistics/* from a client without header X-Agro-Client=app/android/ios is refused with APP_REQUIRED (middleware main.py ~300). Logistics v2 is under this prefix, so it is covered. LIMIT: the header is client-chosen, so anyone can send it. The only real check is attestation (verify_app_attestation): with no App Check token or signature, production falls to "transitional_auth_gated" and PASSES unless ENFORCE_APP_ATTESTATION=true. So the server refusal is bypassable by a script. It stops the website, not a determined caller.
- The legacy booking routes (logistics.py:405, 542) read the platform from the client header X-Client-Platform, defaulting to web; spoofable the same way.
- Allow-listed on web: /api/logistics/available-drivers, locations, vehicle-categories, driver and company registration, upload-document.
- Website UI: index.html (and the page copies) still contains the full booking UI (logisticsSteps, lSearchDrivers, route calculator, trip tracking link). Its only gate is an optional dialog; if app-access-dialog.js is missing or the check throws, it returns true (fails open, index.html:9611-9615). Owner rule (nothing about bookings on the website) is therefore NOT met today.
- The agro_mart_ordering / agro_gpt / membership_plans modes are Global ON, Web full, App full by default; no change proposed without your approval.

## Proposed fix (needs your approval; nothing applied)
1. Set logistics_booking to Web preview_app_required, App full, Global OFF through a migration, with an audit entry.
2. Replace "Switch Web Mode" with explicit controls: Global on/off, Web dropdown (off, preview_app_required, full), App dropdown (disabled, full), a confirm step showing old and new values, old value stored in the audit entry.
3. Make ONE source of truth for "booking open": the v2 route gate should also read app_feature_configs (and the other two switches should be reconciled), so the admin screen controls what users see.
4. Remove the booking UI from the website pages and redirect those routes to the existing "Get the app" card.
5. State the limit: header-based platform detection is not secure; real enforcement needs ENFORCE_APP_ATTESTATION=true with Firebase App Check in the app.

## APPLIED (2026-12-16) — see AUDIT_REPORT.md "FILE 10 FIX — RESULT"
Items 1-4 of the proposal are done in code (migration 0027, explicit admin controls with confirm and old/new audit, single gate, website card only). Item 5 (attestation) is NOT changed: it needs Firebase App Check in the app and your decision.
