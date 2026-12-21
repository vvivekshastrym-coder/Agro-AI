# Maps inspection (File 5, Step 0)

Date: 2026-12-14. Branch: `feature/integrate-maps-first`, created from `feature/build-now`.
Method: code reading only. Nothing was run against Google or production, and no code was changed.

## 1. Fix first: holes in the existing map routes

`backend/app/routers/logistics_maps.py` is identical on `origin/main`, so these are probably live. Production was not checked. `/api/maps/*` is not in the app-only list, so a website login token is enough.

| Route | What any signed-in user can do |
|---|---|
| `POST /api/maps/farm-pins/{id}/verify` | Mark any pin "driver verified". No driver or ownership check. |
| `POST /api/maps/trips/{id}/location-consent` | Turn location sharing on or off for any trip, which forges the driver's consent. |
| `POST /api/maps/trips/{id}/status` | Write status and audit entries on any trip, and stop its sharing. |
| `POST /api/maps/route`, `/geocode`, `/route-matrix` | Spend Google money on arbitrary requests. The matrix has no size limit and is costed as one flat ₹1.20 call. |

Also in `services/map_provider.py`: `autocomplete` does not check the response status, so a rejected key returns "available" with no suggestions.

**Status (step 6.0, 2026-12-14): fixed and committed on this branch, not deployed.** The table above describes the code before the fix.

- Pins: only an approved driver on an active trip for the pin's owner can verify one.
- Consent and status: only the assigned driver. A new driver does not inherit the old driver's consent.
- Route and route matrix: Super Admin only, for connection testing. Matrix limited to 10 pairs and costed per pair.
- Geocode: 10 a minute and 50 a day per user. The daily figure is a protective default you can change.
- A rejected key now reports "unavailable" for autocomplete.
- Also found and fixed: the farmer's driver-location view crashed when a position existed, and could show a position not belonging to that trip.

## 2. Where location, address and distance are used

| Area | Today | Gap |
|---|---|---|
| Booking (`Transport.tsx`, `logistics_v2.py`) | Village, taluk, district, PIN code, landmark; phone GPS if allowed; drop as text | No autocomplete, map pin or saved pickup points |
| Distance and fare (`logistics_core.py`) | Distance typed by hand, quote labelled approximate, admin fare table | No road distance; quote does not snapshot provider or duration |
| Dispatch (`logistics_core.py`) | Straight-line ranking, waves, first accept wins | No road distance for top candidates |
| Driver (`DriverMode.tsx`, `drivers.py`) | Foreground location posts | No offline queue for pings confirmed; no navigation link to the drop confirmed |
| Older trip flow (`logistics.py`) | Still mounted; calls the map provider | Two booking flows; maps should go only into `v2` |
| Farm (`Farm` model, `agri.py`) | Latitude, longitude, `gps_boundary` column, typed acres | No drawing screen or server area calculation found |
| Onboarding, Weather, website pages | GPS; some call OpenStreetMap Nominatim directly from the device | Coordinates go to a third party outside the server |
| Drone jobs (`drone.py`) | Typed acreage | Not linked to a saved farm; no airspace record found |
| Mandi, Mart | District and PIN text | No change in this work (Mart is not to be built here) |
| Admin (`LogisticsMapsAdmin.tsx`, `LogisticsOperations.tsx`) | Budget, feature settings, board with typed distance | No map view |

## 3. What already exists

- `MapProvider` interface with `GoogleProvider` and `NoopMapProvider` (geocode, reverse geocode, autocomplete, route, matrix). There is no separate `RoutingProvider`.
- Tables for farm pins, trip location consent, map budget (default ₹250 a day, ₹5,000 a month) and usage counters; per-user rate limits.
- `tests/test_logistics_maps_phase_a.py` (not run for this inspection).
- No `GOOGLE_MAPS` variable in the local `.env`. Vercel settings were not checked.

## 4. Conflicts with your prompt

The master prompt wins where they differ.

1. **Website maps.** Master decision 2: no logistics, map or tracking pages on the website. So maps go in the app and admin console only. No web-domain map key is needed for farmers.
2. **Edge Functions.** The backend is FastAPI on Vercel. Server map calls stay there, and the server key goes in Vercel environment settings, not Supabase secrets.
3. **RLS.** The server connects as database owner and bypasses RLS. Privacy must be enforced in the API, with RLS as a second layer.
4. **Android key.** The Play app is the Flutter shell showing web pages from `https://localhost`. A map drawn there cannot use a package-and-fingerprint key; it needs a referrer-restricted browser key, which is weak protection (anyone can serve from localhost). Use a separate key limited to Maps JavaScript only, with a low daily quota. A native map would mean changing the shell, which you have ruled out.
5. **Content security policy.** `vercel.json` and `backend/app/main.py` do not allow Google's map script. The admin map needs that allowance.

## 5. Proposed changes

| Phase | Changes | Migration risk |
|---|---|---|
| **6.0** (new) | Ownership and role checks on the routes above; cap matrix size; fix autocomplete status check; tests | None |
| 6.1 | Add `RoutingProvider`; address search and pin in the app through the server; replace direct Nominatim calls in the app; connection, bad-key and quota tests; `docs/INTEGRATION_DECISIONS.md` from Google's current terms | None |
| 6.2 | Farm pin and boundary drawing, server area and validation, consent, "not a land record" note | Low: new columns or table (`0024`) |
| 6.3 | One road-distance call per booking, quote snapshot, expiry and lock; typed distance stays as the fallback | Low: new quote fields; existing bookings untouched |
| 6.4 | Road distance for the top few drivers only; navigation link after PIN, rate lock and photo | None |
| 6.5 | Consented trip location, offline queue, position age, retention job, road notes and "route not found" | Medium: ping retention deletes data |
| 6.6 | Cost dashboard, 70% alert, automatic switch-off, kill switch, accuracy report | Low |

Not possible without data from you: restricted-area overlap rejection (no list exists) and vehicle road-limit warnings.

## 6. Questions for you

1. Approve this list, starting with 6.0?
2. Pilot district, taluk and a few real villages?
3. Vehicle types and their road limits?
4. Daily and monthly map budget in rupees (keep ₹250 and ₹5,000)?
5. Pickup-distance pay and staff rate changes: you chose earlier to keep both as admin settings, set to off. Still right?
6. There are 27 modified and 4 untracked files of earlier work carried onto this branch. Commit them separately before maps work starts?
