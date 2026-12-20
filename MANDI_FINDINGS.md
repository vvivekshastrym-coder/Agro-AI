# MANDI_FINDINGS.md (File 20, inspection step)

Written 2026-12-20 on branch `feature/mandi-live-prices`, before any File 20 code. Earlier notes: `MANDI_INSPECTION.md` (Phase 2) and `MANDI_MANUAL_INSPECTION.md`.

## Stack difference (affects how the prompt is built)
The prompt says Supabase RLS, Edge Functions and Realtime. This repo's Mandi runs on **FastAPI + SQLAlchemy** (Postgres in production, SQLite locally). Writes already go through server code that checks the admin role, not through the browser. So:
- "RLS and server function" becomes **server-side role and scope checks in FastAPI** (already the pattern in `admin_mandi.py`) plus a DB-level CHECK/trigger where possible.
- "Realtime" becomes **short polling or Server-Sent Events from FastAPI**, unless the owner wants Supabase Realtime on the Postgres tables. To decide.

## What already exists (reuse, do not duplicate)
**Tables** (`backend/app/database/models.py`): `mandi_markets` (state, district, market_name, taluk, is_active), `mandi_commodities` (canonical_name, category, default_unit, is_active) + `mandi_commodity_aliases`, `mandi_prices` (min/modal/max, unit, market_date, entered_by, source, hold_reason, direct_publish, bulk_batch_id, CHECK min<=modal<=max and >0), `mandi_price_history` (insert-only: old/new values, who, when, reason), `mandi_evidence`, `mandi_conflicts`, `mandi_freshness_rules`, `mandi_publish_settings`, `mandi_admin_scope` (assigned states and market ids per user), `market_prices` (old feed table).

**API** (`routers/admin_mandi.py`, `services/markets/manual_mandi_service.py`, `mandi_publish.py`): manual price entry, evidence upload, history (+CSV export), undo of a recent entry, bulk CSV/Excel preview and commit, freshness rules, publish settings, scope checks, conflict handling. Roles allowed to enter: super_admin, admin, supervisor, staff.

**Admin screen** (`admin/src/pages/MandiManagement.tsx`, `MandiPublishPanel.tsx`): tabs for overview, manual entry, issues, verification queue, conflicts, history, monitoring, freshness, and "Bulk Upload, Undo & Holds".

**Farmer side:** the website reads `/api/markets/prices`; the app (`agro-ai-app/src/pages/Market.tsx`) reads `/api/market/mandi` through `mandiPrice()` in `lib/ai.ts`.

## Gaps against File 20
| File 20 asks for | Today |
|---|---|
| Publish at once, warnings that staff confirm | Phase 2 publishes directly, but **holds** a price for review when >30% from the 30-day average, on a first price, or when evidence is missing. Warnings are not "confirm each row". |
| Super Admin only changes structure; staff request new commodity | Commodity add exists; request-and-approve flow for non-super-admin **not found**. |
| Staff limited to markets | `mandi_admin_scope` exists (states and market ids); needs checking it covers plain `staff` and shows "who is limited". |
| Status board per market (updated today / last date / never) | Overview exists; per-market board **not found**. |
| Quick entry grid for a market and date, copy yesterday | **Missing.** Entry is one price at a time. |
| Append-only versions + Super Admin restore of an old version | History is insert-only; **undo** exists for recent entries; "restore any previous version" **missing**. |
| Kannada names for markets and commodities | No Kannada columns on `mandi_markets` or `mandi_commodities`. **Missing.** |
| Active/Kannada/English search in the app | App search is by English market name only. |
| App district / market / commodity pickers from real data | `Market.tsx` has a **hard-coded district list** (Mandya, Mysuru, ...) and a hard-coded crop list. Must read from the database. |
| One data source for app and website | **Two paths** (`/api/markets/prices` vs `/api/market/mandi`). Staff prices must show in both. Check that Phase 2 joined them for the app. |
| "Updated X ago", "Old price" after 2 days, "Not updated yet" | Stale rule is **7 days** (owner rule from Phase 2). File 20 says 2 days. Conflict, owner to confirm. |
| Live update without reload | **None.** No Realtime, SSE or polling. |
| Trend arrows from real history | Not present in the app. |
| Offline last prices with "Offline" label | Not present on Mandi. |
| Mandatory farmer note about staff-collected prices | Text says "prices entered by the Agro AI team"; the exact note is missing. |
| PDF upload and extraction | **None.** No PDF library or OCR in `requirements.txt`. |
| Stale-market alert on admin dashboard | Monitoring tab exists; dashboard widget not confirmed. |

## Conflicts to settle before building
1. **Approval vs warnings.** Phase 2 decision: hold unusual prices for a second person. File 20: publish at once, staff confirm flagged rows. File 20 is newer, so the plan is to replace holds with confirm-before-save warnings. This reverses a Phase 2 safety rule, so it needs the owner's yes.
2. **Stale limit** 7 days (Phase 2) vs 2 days "Old price" (File 20).
3. **Maker-checker.** The database has `chk_mandi_prices_maker_checker` (a verifier cannot be the enterer). Direct publish makes it unused for staff rows; it should stay for any feed or verified flow.
4. **Supabase vs FastAPI** as above.

## Proposed build order (stop after each, commit small)
1. Migration (backup first): Kannada name columns, commodity-request table, version number on history, `staff` scope. No seed data.
2. Server: one write function (role + scope + validation + history + audit in one transaction), warnings instead of holds, restore (Super Admin), commodity requests, per-market status.
3. Admin: status board and quick entry grid with copy-yesterday, warnings dialog, extend bulk upload.
4. App and website: read real districts/markets/commodities, Kannada search, freshness labels, note, polling/SSE, offline cache.
5. PDF upload (needs a library and real sample PDFs; otherwise NOT TESTED).
6. `MANDI_TEST_REPORT.md` and the staff guide (English and Kannada draft).

## Not done yet
No code or data was changed. Nothing was deployed. The working tree already had many uncommitted changes from other work; this branch was created from it and only this file is committed.
