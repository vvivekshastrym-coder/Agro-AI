# Mandi inspection (Phase 2, step S1)

Written 2026-12-08, before the Phase 2 changes. An earlier and longer note is in `MANDI_MANUAL_INSPECTION.md`.

## What was there
- **Two price systems.**
  - The website (`index.html` Mandi view) reads `/api/markets/prices`, which uses `mandi_prices` through `ManualMandiService.get_farmer_prices`.
  - The app (`agro-ai-app/src/pages/Market.tsx`) reads `/api/market/mandi`, which uses the live data.gov.in feed and then the old `market_prices` table.
  - So **prices entered by staff never reached the app.**
- **Every staff price waited for a second person.** Manual entry saved as `pending_verification`, and only Supervisor or Super Admin could approve it. There was no direct publish, no undo, no bulk upload and no monthly view.
- **Farmers only saw evidenced staff prices.** The farmer query showed `admin_entered_unverified` rows only if Super Admin used "explicit publish", so staff prices without evidence stayed hidden even after approval.
- **Price checks:**
  - Prices out of order (min, modal, max) are refused, and the table's CHECK constraint enforces this too.
  - A staff price is refused when a government row exists for the same or a later date.
  - A change over 40% against the median of the last 7 reports was flagged only; it did not block or hold the price.
- **"Stale" came after 72 hours**, because anything past `delayed_hours` counted as stale. The owner's rule is 7 days.
- **Anonymous reads had no rate limit.** `/api/markets/*` was open to anyone with no limit.
- **The website pages are copies.** `/mandi`, `/schemes` and `/diagnose` are all served from `index.html` (`seo_pages.render_spa_seo_html`). The separate `mandi.html`, `schemes.html` and `diagnose.html` files are older copies and were not edited, as in Phase 0.

## Decisions applied (owner answers, 2026-12-08)
- Hold a price for review if the modal price is more than 30% away from the 30-day average.
- Also hold the first price ever entered for a market and commodity.
- Prices with min, modal and max out of order are refused rather than held, because the database cannot store them.
- Grey a price as stale after 7 days, but do not hide it.
- Anonymous website visitors can read prices, with a rate limit.
- Price alerts are left for later.
