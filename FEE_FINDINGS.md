# FEE FINDINGS (File 14, Step 0 — read-only, nothing built)
Source: code reading (branch audit/file12). Production data NOT read.

## 1. What exists today
- **Fee table `lg_village_fees`** (models.py:3455): state, district, village, `fee_paise`, updated_by/at. Unique per state+district+village. A village of `*` is a district default; `*`/`*`/`*` is a global default.
- **Lookup `prebooking_fee()`** (services/logistics_core.py:152): exact village, then district default, then global default, else None (booking is refused with FEES_NOT_SET). **There is no distance in the lookup.** The fee depends only on the pickup village.
- **Changing fees:** through the governance system (`lg_village_fees`, governance.py:655-725). An Admin with logistics edit permission PROPOSES; only the Super Admin approves or rejects (governance.py:466, 489); there is a before-snapshot and a revert; actions are audited. This matches your rule (Admins request, Super Admin approves) and can be reused.
- **Admin screen:** admin/src/pages/LogisticsOperations.tsx shows and proposes village fee rows. No slab table, no versions view, no "preview a fee" tool, no effective dates.
- **Fare (paid to the driver):** `lg_vehicle_fares` (km slabs, per-km rate, minimums) via `compute_fare`; shown as an approximate quote. Kept separate from the fee already.
- **Fare screen in the app:** agro-ai-app/src/pages/TransportBook.tsx lines 238-300 show the fare, "Pay now" with `booking_fee_paise`, and the entered distance. Distance is typed by the farmer (optional); staff can correct it (admin_logistics_v2.py:259, event `distance_entered`).
- **Booking record `lg_bookings`:** `prebooking_fee_paise`, `fee_status` (pending, paid_online, received_offline, collect_by_driver, waived, refunded, kept), `fee_receipt_ref`, `fee_recorded_by/at`, `distance_km`, `quote` (JSON snapshot of the fare).
- **Receipt:** staff endpoint `/bookings/{id}/fee-received` (admin_logistics_v2.py:274). Offline receipt needs a reference (RECEIPT_REQUIRED). Dispatch starts only after it (`start_dispatch`). The booking waits in status `awaiting_fee`.
- **Refund:** cancellation rules set `fee_status = refunded` or `kept` (logistics_core.py ~803); staff then record the manual refund with a reference (`/refund-recorded`, mid admin or above).

## 2. What is missing against File 14
1. **Distance slabs.** None. The fee does not change with distance.
2. **Rounding up and boundaries.** Not applicable yet; needs a new rule (round up to whole km, slab upper end inclusive, +₹30 per further 10 km after 40 km).
3. **Village override fields:** taluk, active flag, effective date. Table has none of them. Also today a village row is the ONLY fee source (and the district default), which is different from "override wins over the slab".
4. **Slab table and its versions/effective dates, preview tool, validation** (gaps, overlaps, positive whole rupees, open-ended last slab, known district). Existing validation only checks that fee_paise is a whole number from 0 to 10,000,000 and no duplicate rows. There is no list of known districts to check against (must confirm where the district list lives).
5. **Locked quote:** the booking stores the fee amount but NOT which rule produced it, the distance used, or where the distance came from. The `distance_km` column is overwritten by staff corrections. There is no `distance_source` (typed / staff / routing).
6. **Fee receipts and refunds are NOT in an append-only ledger.** They are trip events plus the `fee_status` flag. The table `lg_ledger` is the DRIVER balance (fees the driver collected) and does not record farmer fee receipts or refunds. "Refund = reversing ledger entry approved by the Super Admin" is not implemented: the refund note is recorded by a mid admin, not the Super Admin.
7. **Tolls, GST:** neither exists as a fee line. `compute_fare` has a toll amount in the fare only. No GST switch.
8. **Second fare-screen line and refund rule before paying:** the screen shows the fee and the approximate fare; whether the cancellation rule is shown before payment must be checked in TransportBook.tsx (the `cancellation_rules` come from /config). Kannada strings for new lines are missing.
9. **Maximum cap and refund rules** are your decisions (see questions).

## 3. Proposed design (not built)
- New table `lg_fee_slabs` (version, from_km, to_km nullable for the open-ended last slab, fee_rupees, per_extra_10km nullable, active, effective_from, created_by) and add to `lg_village_fees`: taluk, active, effective_from. New governance change type `lg_fee_slabs` reusing propose/approve/snapshot/revert and audit.
- New function `compute_booking_fee(db, state, district, taluk, village, distance_km)`: ceil(distance) then village override (active and effective) else slab. Returns fee, rule type and id, distance used. Keep the old village-only lookup as the fallback ONLY when no slab table is published (so existing districts keep working).
- Store on the booking: `fee_rule_type`, `fee_rule_id`, `fee_distance_km`, `distance_source`. Existing bookings are not recomputed.
- New append-only table `lg_fee_ledger` (booking_id, kind receipt|refund|reversal, amount_paise, reference, recorded_by, approved_by, created_at); no updates or deletes allowed by code. Refund reversal needs Super Admin approval.
- Admin: one new "Booking fee table" screen with slabs, village overrides, effective dates, version history and the preview tool. Staff read-only plus preview.
- App: reuse the fare screen. Add the distance source note ("distance entered by hand"), the two labelled lines, the cancellation rule before paying. Kannada and English strings.

## 4. Migration risk
- Existing `lg_village_fees` rows hold paise amounts; keep them as they are. Because a village row is today the ONLY fee, I would keep them working as village overrides (active, effective now) so no existing district changes price when slabs are published. Open question: whether the district/global default rows ('*') should stay as fallbacks or be retired.
- Rupees vs paise: the owner rules are in whole rupees; the code stores paise. Slab fees will be stored in paise (rupees x 100) to stay consistent.
- Production has not been read. I do not know if real bookings or fee rows exist; the migration will be additive (new tables and nullable columns), no deletes, plus a rollback file.
- The fee must be shown to the farmer BEFORE a distance is known when the farmer leaves distance empty (it is optional today). Slab fee needs a distance, so the booking step must require a distance (typed) or the quote must refuse. This is a behaviour change.
- Earlier test expectations for fees at 10/11/20/21... km (File 11) cannot pass today because the fee ignores distance.

## 5. Questions for you (from your prompt, still open)
1. Which district and villages open first, and which villages need a fixed fee?
2. Maximum cap on the fee for very long trips?
3. Refund rules: before a driver accepts; after acceptance; after pickup; and when no driver accepts. (Today's rules live in `cancellation_rules` in the logistics settings; I have not read their current values.)
4. Is distance mandatory at booking from now on (needed for the slab)?
5. Keep the old village-only fees as a fallback, or require the new slab table before booking opens?

Waiting for your approval before building.
