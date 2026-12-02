# Agro AI — Manual Mandi Price Management

## 1. Overview
Agro AI's Mandi Price system combines **automatic government/official feed ingestion** (AGMARKNET, e-NAM, Karnataka APMC) with a **maker-checker manual fallback workflow** inside a single `mandi_prices` data model. Both the Farmer Website (`mandi.html`) and the Capacitor Mobile App (`agro-ai-app`) read from the same shared typed API (`src/features/mandi/api.ts` -> `/api/markets/prices` and `/api/markets/filters`).

- **No seed prices:** Missing prices are never turned into `0` or filled with fake/benchmark data.
- **No silent overwrites:** A manual record can never overwrite a newer or higher-priority verified official record without an explicit `super_admin` override and written reason.
- **Immutable audit & history:** `mandi_price_history` and `admin_audit_logs` are insert-only; expired/stale records are marked `expired` and retained in history.

---

## 2. Roles & Maker-Checker Permissions
| Role | Capabilities |
| :--- | :--- |
| **`super_admin`** | Full access: manual entry, verification, conflict resolution, freshness rules editor, source monitoring, override newer official records with written reason. |
| **`admin` (`mandi_admin`)** | Create/edit own drafts and submit for verification for assigned markets/states (`mandi_admin_scope`); upload evidence. Cannot verify own entries. |
| **`supervisor` (`mandi_supervisor`)** | Verify (`approve`) or `reject` (written reason required) records for assigned markets. **Blocked from verifying own entries** (maker-checker enforced in DB & service). |
| **`staff`** | Create drafts for permitted markets; cannot verify or publish. |
| **Farmers / Guests** | Read-only access to `verification_status = 'verified'` and `is_test = false` records via `v_farmer_mandi_prices` and `/api/markets/*`. Never see Draft, Pending, Rejected, Expired, or admin-only fields. |

---

## 3. Manual Workflow
1. **Detection:** After each sync (`POST /api/admin/mandi/sync`), `detect_data_quality_issues()` flags `missing_today`, `stale`, `failed_fetch`, and `suspicious_change` (>40% vs 7-report median; flagged only, not blocked) in `mandi_data_quality_issues`.
2. **Entry:** Admin/Staff opens **Admin Console → Mandi Management → B. Manual Price Update** (or clicks **Enter Price** from **C. Missing / Stale Queue**), selects a catalogue Market & Commodity, enters Min/Modal/Max (`> 0`, `min <= modal <= max`), Unit (`quintal`, `kg`, `tonne`, `other`), Reporting Date (`<= today`), Source, and optional Evidence (JPG/PNG/WebP/PDF, max 5 MB, EXIF stripped, stored in private bucket/directory).
3. **Verification:** Supervisor/Super Admin reviews in **D. Verification Queue**, views signed-URL evidence (5-minute expiry, audit-logged), compares against latest official price, and clicks **Approve** or **Reject** (reason required).
4. **Conflict Resolution:** If an approved manual price differs from a verified official price for the same `(market, commodity, variety, grade, unit, reporting_date)`, both are kept, `conflict_flag` is set, a `mandi_conflicts` row is created, and farmers see the highest-priority verified record until resolved in **E. Conflicts**.

---

## 4. Source Priority & Farmer Labels
Lower priority number wins when reporting dates are equal:
1. `official_feed` (Official market data) → Label: `"Official source"`
2. `authorised_feed` (Authorised official feed) → Label: `"Official source"`
3. `verified_apmc_report` (Verified APMC report) → Label: `"Official source"`
4. `admin_entered_with_evidence` (Admin-entered with evidence) → Origin: `"Manually Updated"`, Label: `"Manually updated by Agro AI team - source supported"`
5. `admin_entered_unverified` (Admin-entered without evidence) → **Never published** unless `super_admin` explicitly publishes with Label: `"Manually updated - not independently verified"`
6. `third_party` (Approved third party) → Label: `"Approved market source"`

---

## 5. Freshness Rules (Configurable)
Defaults in `mandi_freshness_rules` (`scope = 'global'`), editable by `super_admin` in **H. Freshness Rules** (since many mandis do not report daily):
- **Fresh:** `<= 24` hours from `reporting_date`
- **Delayed:** `> 24` and `<= 72` hours
- **Stale:** `> 72` hours (shows a stale warning on farmer cards; never presented as today's live price)
- **Expired:** `> 168` hours (marked `expired` by `expire_old_records()`, retained in history)
- **Suspicious Change:** `> 40%` deviation from market's 7-report median (flagged in queue, not blocked)
