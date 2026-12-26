# File 29: test report (26 Dec 2026)

## NOT WORKING
See "NOT WORKING / NOT BUILT" in SETTINGS_GAP_FINDINGS.md.

## FIXED (automated tests on a local test database; 763 pass)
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
| cancellation_rules.*.fee | refund (also: partial with deduct_paise, keep) |

## Database
Migration `supabase/migrations/0031_logistics_first_booking_discount.sql` (one column, with rollback). The server also adds the column itself at start-up, so publishing changes the database: back up first. Nothing was applied to any live database, nothing was deployed, and no data was created outside the local test database.

## Decisions waiting for you
1. Cancel after a driver accepts: how many rupees? Farmer no-show: keep all, part, or refund?
2. Discount below the vehicle minimum: capped now. Allow it instead?
3. Who bears the Rs 200? Now the driver receives less. If Agro AI should repay the driver, that needs a ledger entry.
4. Verified phones only: with OTP pending, very few farmers will qualify. Wait for DLT, or count unverified numbers?
5. Unpaid booking: 15 minutes? Payment confirmation wait: 24 hours?
6. Waiting charge: build it, or none in the pilot?
7. Calling hours, and who answers.
8. Fares. Proposal for both Tata Ace ("auto_mini") and Bolero ("pickup"): base Rs 450 + Rs 50 per km, minimum Rs 600 (16 km Rs 1,250, 17 km Rs 1,300, 18 km Rs 1,350). The app lists these as two classes. Fares for the other classes?
9. Should only the Super Admin approve a change to a locked rate?
