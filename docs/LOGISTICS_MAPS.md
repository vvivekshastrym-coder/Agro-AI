# Agro AI — Logistics Maps, App-Only Access & API Security (`Phase A`)

## 1. Phase A Architecture
- **Provider Abstraction:** `backend/app/services/map_provider.py` (`GoogleProvider` + `NoopMapProvider`). All paid calls (`Routes`, `Route Matrix`, `Geocoding`, `Places Autocomplete`) execute server-side using `GOOGLE_MAPS_SERVER_KEY`. Never returns guessed distances or ETAs.
- **Farm-Gate Pins (`farm_gate_pins`):** Farmers and drivers save GPS pins validated against India bounds (`lat 6.5..37.6`, `lng 68.0..97.5`), with optional gate photo URL and `verified_by_driver` flag.
- **Navigation Hand-off:** Driver app hands off turn-by-turn navigation to the device's Google Maps navigation intent first (`https://www.google.com/maps/dir/?api=1&destination=lat,lng`) for \$0 API cost and offline support.
- **Driver Foreground Location Sharing:** Explicit opt-in consent per trip (`POST /api/maps/trips/{id}/location-consent`), foreground-only, stops automatically on `delivered`/`cancelled`. Farmers can view location only during an active accepted trip.

## 2. Play Console Location Declaration (Foreground-Only)
- **Foreground Location Only:** Phase A does **not** request `ACCESS_BACKGROUND_LOCATION`.
- **Play Console Declaration:** Declare foreground location (`ACCESS_FINE_LOCATION`) used only while the driver has an active trip open and has opted in to share live ETA with the farmer, with a persistent foreground service notification.

## 3. App-Only Premium Access Matrix
- `logistics_booking`: `enabled_globally = false`, `web_mode = preview_app_required`, `app_mode = full`.
- `agro_mart_ordering`, `agro_gpt`, `membership_plans`: `enabled_globally = true`, `web_mode = full`, `app_mode = full`.
- Web preview dialog (`js/engine/app-access-dialog.js`) shows *"Android app coming soon"* + *"Notify me at launch"* waitlist until `play_listing_verified = true` and `play_store_url` + `android_package_id` are set by Super Admin.
- Driver & company registration (`drive.html`, `/api/logistics/partners/*`, `/api/drivers/*`) remain open on the web.

## 4. API Security & Rate Limiting
- Shared atomic DB counter (`api_rate_limits`): `route` 10/min/user, `route-matrix` 3/min/user, `geocode` & `farm-pins` 60/min/user.
- Repeated 429 spikes (>=5 in 10 min) trigger temporary `abuse_blocks` (15 min) reviewable by Super Admin.
- Internal daily/monthly INR budget caps (`map_budget_config`, `map_usage_counters`) shut off paid map calls when exceeded.
