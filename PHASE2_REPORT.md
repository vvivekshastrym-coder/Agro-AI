# Phase 2 report: Mandi publishing, schemes sync, diagnosis history, About Us

Branch `feature/build-now`, 2026-12-08. Not pushed, not deployed.

There are no payment, map, SMS, WhatsApp or push features, and no stubs for them. Notes from before the work started are in `MANDI_INSPECTION.md`.

## What was built

### Mandi (owner answers: 30% from the 30-day average, stale after 7 days, anonymous read with a rate limit, alerts later)

**Direct publish:** A staff price is published at once unless one of these holds applies:
- It is the first price ever entered for that market and commodity.
- The modal price is more than 30% away from the average of the last 30 days.
- The reporting date is more than 7 days old.
- It is part of a bulk file in which more than 20% of the rows would be held. In that case every row in the file is held.

Held prices wait in the existing verification queue, with the reason shown. Admin, Supervisor or Super Admin can release them, but never the person who entered the price (the database constraint enforces this).
- Prices with min, modal and max out of order are refused, not held, because the table cannot store them.

**Undo:**
- Staff can undo their own entry within 30 minutes.
- Admin, Supervisor and Super Admin can undo at any time.
- Undoing a new price withdraws it. Undoing an edit restores the previous values from the history.
- A reason is required, and every undo goes to the history and the audit log.

**Thresholds:** The thresholds are kept in the new `mandi_publish_settings` table. Only Super Admin can change them, and changes are logged. Everyone else can read them.

**Bulk CSV upload:**
- First a check step that saves nothing. It shows the result for each line: error, hold or publish.
- Then a save step that stores the valid rows and returns an error file for the others.
- Limits: 2,000 rows, 1 MB.

**Government data first:** A government row beats a staff row for the same market and date, on both the website and the app. Entering a staff price over a government row for that date is still refused, as before.

**Labels and stale prices:**
- Labels read "Government (data.gov.in), updated DD Mon" or "Manually updated by Agro AI, DD Mon".
- After 7 days a price is greyed and marked as old, not hidden.
- The freshness badge now turns "stale" after the rule's `stale_hours` (168), not after 72 hours.

**Monthly figures:** `GET /api/markets/monthly` returns, for each month:
- average modal, lowest min and highest max price;
- days reported and the change from the month before;
- "limited data" when fewer than 5 days were reported.

It uses published prices only. The website has a new "Monthly summary" button on the price card.

**"Price looks wrong?":**
- This creates an open item in the existing Missing / Stale queue (type `farmer_report`).
- Repeat reports add to the count.
- Limited to 5 reports per IP every 10 minutes.

**Rate limit:** Anonymous reads of `/api/markets/prices`, `/filters` and `/monthly` are limited to 60 per minute per IP, using the database-backed limiter that already existed. Signed-in requests are not limited.

**App sync:** The app's `/api/market/mandi` now merges in the same published prices the website shows. Before this, staff-entered prices never reached the app.

### Government schemes, synced with the website
- Every scheme endpoint now returns:
  - the official page link;
  - the date our team last checked it;
  - a recheck reminder (never checked, or checked more than 90 days ago);
  - a disclaimer.
- New `POST /api/schemes/{slug}/report-outdated` (rate-limited) sends a report to the content team.
- **New app screen** `/schemes` reads the same `government_schemes` table as the website.
- **Website:** each scheme card now shows the check date, the official page link and a "Looks out of date?" button, with the disclaimer below the list.

### Diagnosis history, shared by the website and the app
- New endpoints:
  - `GET /api/diagnosis/history/summary`
  - `GET /api/diagnosis/history/export.csv`
  - `DELETE /api/diagnosis/history/{id}`: only your own reports; deleting twice is not an error.
- **App** Diagnose screen:
  - New "My past checks" section, with details, delete and CSV download.
  - **Offline queue:** a photo taken without signal stays on the phone (at most 3 photos). It is sent later with the same request id, so the server never charges or stores it twice. It is sent when the phone is back online or the screen is opened.
- **Website** Diagnose view: the same "My past checks" list, with delete and download.

### About Us
- New `site_content` table, with a draft and a published version for each language (en, kn, hi).
- Content staff write drafts. Only Admin or Super Admin can publish or unpublish, and every action is audited.
- Public `GET /api/content/about` returns published text only. Kannada and Hindi fall back to English.
- **New app screen** `/about` shows "This page is being prepared" until the team publishes something. No business details were written by me.

### Database
- Postgres migration `phase2_content_mandi_v1` creates the three new tables: `mandi_publish_settings`, `scheme_outdated_reports`, `site_content`.
  - Each has RLS on and anon/authenticated access revoked.
- New columns:
  - `mandi_prices`: `hold_reason`, `direct_publish`, `bulk_batch_id`.
  - `government_schemes`: `official_source_url`, `last_verified_at`, `last_verified_by`.

## Added menu items and screens (UI freeze list)
| Where | Added |
|---|---|
| App → More | **Govt Schemes** card (opens `/schemes`) and **About Agro AI** card (opens `/about`), at the end of the list. Nothing else on More changed. |
| App → Diagnose | "My past checks" section below the existing card. A notice appears when a photo is waiting offline. |
| App → Market | Old prices are greyed, with an "Old price" line. The label line uses the new wording. The subtitle now says prices come from government reports and the Agro AI team, because the old "Official market reports only" was no longer true. |
| Admin sidebar | **Content & Schemes**, a new menu item with three tabs: Schemes, Out-of-date reports, About Us. |
| Admin → Mandi Management | New sub-tab **I. Bulk Upload, Undo & Holds**. The verification queue shows hold reasons. The entry message now says "Published" or "Held because…". |
| Website (`index.html`) | Mandi card: Monthly summary and "Price looks wrong?" buttons, greyed when old. Scheme cards: check date, official page link and "Looks out of date?". Diagnose: "My past checks". |

## Evidence
| Check | Result |
|---|---|
| Full backend suite `python -m pytest backend/tests` | **PASS**: 572 passed (4 min 28 s) |
| Mandi, market, scheme, diagnosis, Phase 2, RBAC, feature access and py3.12 tests, rerun after the last backend edit | **PASS**: 133 passed |
| New `test_phase2_mandi_content.py` | **PASS**: 23 tests |
| App `tsc --noEmit` and `npm run build` | **PASS** |
| Admin `tsc --noEmit` and `npm run build` | **PASS** (admin/dist restored, not committed) |
| Website inline scripts parse (`new Function` over each `<script>`) | **PASS**: 6 scripts, 0 errors |
| After-screenshots in `scratch/qa/after-phase2-2026-12-08/`: local backend, throwaway SQLite DB, guest farmer | **PASS**: see the list below |
| RLS on real Postgres | **NOT TESTED**: migration not run against Supabase (not deployed) |
| Admin page screenshots (Content & Schemes, tab I) | **NOT TESTED** (typecheck and build only) |
| Real phone: offline diagnosis queue, CSV download inside the Android WebView | **NOT TESTED** (owner) |
| Kannada and Hindi text on the new screens | **NOT TESTED**: Diagnose strings are translated; the Schemes and About screens are English only; needs native-speaker review |

The screenshot folder is gitignored and not committed. It contains:
- app: More with the two new cards; Market with a published staff price and a greyed old one; Schemes; About (not published); Diagnose with the "My past checks" section;
- website: scheme cards.

The tests cover:
- first-ever hold and release by another person (the author cannot release their own hold);
- direct publish, with no admin fields shown to farmers;
- the 30% hold, the old-date hold and the out-of-order refusal;
- government data beating staff data for the same date;
- greying after 7 days;
- undo: own entry within the window, refused after it, mid-level admin at any time, restore from history, nothing left to undo, audit;
- the admin undo endpoint;
- thresholds: Super Admin only, range checks, audit;
- bulk: preview saves nothing and builds the error file; the whole file is held when it has too many outliers; missing columns;
- monthly figures and "limited data";
- wrong-price reports with dedupe;
- anonymous rate limit (signed-in users are not limited);
- the app endpoint merging staff prices;
- scheme fields on every endpoint, check and report flow, https-only links, farmers locked out of admin;
- diagnosis history: same list, CSV, delete only your own, deleting twice is fine;
- About: hidden until published, staff cannot publish, language fallback, unpublish.

## Fixed while building
- The app's Mandi screen never showed staff-entered prices, because it read a different table from the website. It now reads both.
- When the government feed had nothing and only staff prices came back, the app header said "Source: Agmarknet". It now uses the staff label.
- The website's empty-result fallback ("last reported price") could show staff prices that had not been published. It now uses the same visibility rule as everything else.

## Things found, not changed
- `schemes.py` `/my-eligibility` returns a hard-coded "subsidy_opportunities" line and a "₹6,000 to ₹16,000+" fallback. These are pre-existing marketing text, not data. The owner should decide whether to keep them.
- Diagnosis reports store an `image_url` (`/uploads/diagnosis/{id}.jpg`), but the photo is never written anywhere. So deleting a report leaves no photo behind; the link itself is pre-existing and points to nothing.
- `mandi.html`, `schemes.html` and `diagnose.html` are stale copies of `index.html`. They are not served for `/mandi`, `/schemes` or `/diagnose`, and were left unchanged.

## Owner actions
1. Open Admin → Content & Schemes → Schemes. Check each scheme against its official page and press "I checked it today". Until then every scheme says "Not yet checked by our team".
2. Write and publish the About Us text (Admin or Super Admin publishes).
3. Review the Mandi thresholds in Mandi Management → tab I. They are set to your answers now.
4. Phase 3 needs your go-ahead.
