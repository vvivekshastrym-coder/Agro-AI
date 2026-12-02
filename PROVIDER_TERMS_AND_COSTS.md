# Provider Terms of Service & Current Pricing (`STEP 0`)

*Compiled from current Google Maps Platform and Mappls documentation (2025–2026 pricing model).*

---

## 1. Google Maps Platform (Primary Engine — Phase A)

### Pricing Structure (Post-March 2025 Per-SKU Free Caps)
Google retired the shared \$200/month universal credit and replaced it with **per-SKU monthly free usage caps** across three tiers:

| Tier | Free Monthly Cap (Per SKU) | Relevant Services | Baseline Pay-As-You-Go (after free cap) |
| :--- | :--- | :--- | :--- |
| **Essentials** | **10,000 events / month** | Dynamic Maps (Maps JS API), Geocoding API, Directions/Routes (Essentials), Autocomplete | Maps JS: ~\$7.00 / 1,000 loads; Geocoding: ~\$5.00 / 1,000; Routes: ~\$5.00–\$10.00+ / 1,000 |
| **Pro** | **5,000 events / month** | Places Text Search (Pro), Nearby Search (Pro), Elevation | Places Pro: ~\$32.00–\$35.00+ / 1,000 |
| **Enterprise** | **1,000 events / month** | Contact-heavy Place Details, Photorealistic 3D | Higher per-SKU rate; avoid unless needed |
| **Free / Unlimited** | **Unlimited** | Native Mobile Maps SDKs (Android/iOS) basic map loads, Maps Embed API | \$0 |

*Cost-control takeaway:* Always use **field masks** on Places API (New) to stay in Essentials/IDs-only where possible, and enforce daily + monthly internal budget caps in our backend.

### Terms of Service: Caching, Storage & Map Display
- **No Caching / No Bulk Storage (ToS §3.2.3):** You may **not** pre-fetch, index, bulk-download, or permanently store Google route polylines, turn-by-turn directions, distance/duration matrices, or geocoded address databases.
- **30-Day Lat/Lng Exception:** Temporary caching of latitude/longitude values is permitted for up to **30 consecutive calendar days** where specified by Service Specific Terms, after which it must be purged. `place_id` values may be stored to re-fetch fresh data.
- **What Agro AI Stores Permanently:** Only our **own** user-submitted farm-gate GPS pins, trip records, pickup/delivery addresses, and delivery status timestamps — never copied Google route geometries or matrices.
- **No Mixing with Non-Google Maps:** Google Maps Content (routes, polylines, Places results) **must be displayed on a Google map**, not overlaid onto a non-Google base map (such as Mappls or OSM).

### Capacitor Key Restriction Rule
- **Maps JavaScript API inside Capacitor WebView:** Restricted by **HTTP Referrer** (e.g. `https://agroai.live/*`, `https://localhost/*` for Capacitor `androidScheme: 'https'`), **NOT** by Android package + SHA-1.
- **Native `@capacitor/google-maps` (Android/iOS SDK):** Restricted by **Android Package Name (`com.agroai.kisan`) + SHA-1 signing certificate**.
- **Server Key (`GOOGLE_MAPS_SERVER_KEY`):** Stored in backend secrets only, restricted by server IP / API list (Routes API, Geocoding API, Places API). Never exposed in `VITE_*` or frontend bundles.

---

## 2. Mappls / MapmyIndia (Phase B — Deferred until after driver testing)
- **Pricing:** Freemium developer trial credits, then transaction-based pay-per-1,000-calls or annual commercial/enterprise licenses for fleet/VRP.
- **Terms & Caching:** Prohibits bulk storage/scraping of map tiles, geocodes, or routing geometries; real-time routing/ETA must be queried live unless an explicit OEM/offline enterprise license is signed.
- **No Mixing:** Mappls outputs cannot be rendered on top of Google Maps or OpenStreetMap.
- **Phase B Role:** Evaluate Mappls eLoc / Indian rural geocoding as a standalone fallback or second opinion only after Phase A driver testing.
