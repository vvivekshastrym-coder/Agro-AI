# File 29: test report (26 Dec 2026)

## NOT WORKING
See "NOT WORKING / NOT BUILT" in SETTINGS_GAP_FINDINGS.md.

## FIXED (automated tests on a local test database; 766 pass)
- Cancellation charge after a driver accepts; partial refund amount.
- Bigger vehicle class cannot be cheaper than a smaller one (checked at 1 to 200 km, zero load).
- Vehicle class without a fare cannot be booked.
- Unpaid booking expires only when a time is set.
- Unconfirmed payment creates a staff task and is never confirmed automatically.
- "Driver marked paid, I did not pay" creates an urgent task.
- Discount: bookings 1 to 3 get it, 4 does not; cancelling gives it back; verified phone only; end date; stops at the minimum fare; driver offer carries it.
- Out-of-range values are refused.
- Fee slabs: 10 km Rs 70, 11 Rs 100, 20 Rs 100, 21 Rs 130, 30 Rs 130, 31 Rs 160, 40 Rs 160, 41 Rs 190, 50 Rs 190. This tests the calculation with your table; whether that table is published on the live server was not checked.

## NOT TESTED
- Any phone or browser screen, including Kannada at 320, 360 and 390 px. The app type-checks and the admin panel builds. Do: walk the screens on your phone.
- Real driver, farmer or money. Do: one small live booking yourself after publishing.
- Same farmer on a second device (counting is by phone number).
- Postgres column addition. Do: take a backup before publishing.
- Admin request and Super Admin approval for each new key (the existing approval system handles all logistics settings).

## Settings added (default)
| Setting | Default |
|---|---|
| booking_phone_hours | empty |
| booking_fee_payment_timeout_minutes | 0 (off) |
| farmer_payment_confirm_wait_hours | 0 (off) |
| first_booking_discount_enabled | false |
| first_booking_discount_paise | 20000 |
| first_booking_discount_count | 3 |
| first_booking_discount_applies_to | driver_fare |
| first_booking_discount_end_date | empty |
| first_booking_discount_below_minimum | false |
| block_vehicle_without_fare | true |
| farmer_payment_reminder_hours | 0 (off) |
| pickup_free_wait_minutes | 0 (no limit) |
| cancellation_rules.*.fee | refund (also: partial with deduct_paise, keep) |

## Database
Migration `supabase/migrations/0031_logistics_first_booking_discount.sql` (one column, with rollback). The server also adds the column itself at start-up, so publishing changes the database: back up first. Nothing was applied to any live database, nothing was deployed, and no data was created outside the local test database.

## Owner decisions (26 Dec 2026)
| Setting to submit after publishing | Value |
|---|---|
| cancellation_charge_paise | 3000 (Rs 30) |
| cancellation_rules.farmer_no_show.fee | keep |
| pickup_free_wait_minutes | 30 |
| booking_fee_payment_timeout_minutes | 15 |
| farmer_payment_reminder_hours | 2 |
| farmer_payment_confirm_wait_hours | 24 |
| booking_phone / booking_phone_hours | 8050827395 / 6 am - 8 pm |
| first_booking_discount_enabled | true, once the first drivers have agreed to bear the Rs 200 |

- Discount is capped at the vehicle minimum fare. The driver bears it.
- App sign-ups need a verified phone. Staff bookings qualify when staff record that the farmer called from the number or was called back.
- No waiting charge in the pilot.
- Fares: not approved until a second real driver price (another distance) matches Rs 450 + Rs 50 per km, minimum Rs 600. No fares for other vehicles without real prices.

## Still open
Who may approve a change to a locked rate (today: mid-level admin or above).
