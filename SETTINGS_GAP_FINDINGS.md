# File 29: settings gap findings (26 Dec 2026)

## NOT WORKING / NOT BUILT
- Waiting time charge (not wanted for the pilot): the fare table has `free_wait_minutes` and `wait_per_minute_paise`, but no waiting charge is ever added to a trip and there is no farmer confirmation step.
- `pickup_pay_per_km_paise`: the setting is saved but no code uses it. 0 and any other value both mean no extra pay.
- No-driver refund is not immediate after the last wave. The booking goes to "no driver" with an urgent staff task. Automatic cancel and refund runs only after `no_driver_refund_hours` (whole hours, 0 = off).
- A locked rate can be changed by a mid-level admin or above, not only the Super Admin. With `max_staff_rate_change_percent` 0 nobody can change it, the Super Admin included.
- Not built: market days and holidays, village agents switch and commission, rider search limit (there is no rider system), refund [SET] text values, call-back queue, Kannada read-back script, staff daily limits, unusual-activity alerts, grouped Settings page with "Last changed by".
- Receipt and WhatsApp message footers do not show the first-booking discount or the booking phone.
- Staff cannot raise a "farmer says not paid" report from the admin panel for a farmer without a smartphone.
- Report a problem in the app appears only once a driver is assigned, not at every step, and has no photo upload.

## Item by item
| Item | State before | Name | What changed |
|---|---|---|---|
| First 3 bookings discount | Missing | `first_booking_discount_*` | Added, off. Not on receipt, ledger or WhatsApp |
| Cancellation by stage | Partly | `cancellation_rules`, `cancellation_charge_paise` | Charge now applies once a driver accepts; partial refund added; after pickup points to Report a problem |
| Fares per vehicle class | Partly | fare table | Bigger-cheaper tables rejected; class without fare blocked (`block_vehicle_without_fare`) |
| Booking fee slabs | Exists | published slab table | No change |
| Payment confirmation | Partly | - | Wait setting, staff task, No button. The driver's entry still counts the trip as completed internally; the farmer sees it as unconfirmed |
| Unpaid booking timeout | Missing | `booking_fee_payment_timeout_minutes` | Added, off |
| Waiting charges | Partly | fare table fields | Not built |
| Booking phone | Partly | `booking_phone` | `booking_phone_hours` added |
| Staff phone booking | Partly | contacts with consent, channel `staff` | No change |
| Report a problem | Partly | disputes | Types added; two are urgent |
| Dispatch | Exists | `wave_size`, `wave_seconds`, `max_waves`, `wave_radius_km`, `driver_fresh_minutes` | Used by the code. `pin_max_attempts` locks the PIN and alerts staff, who unlock it |
| Pilot area | Exists | `pilot_districts`, village list | No change. Your villages must be in the village list |
| GST | Exists | `gst_enabled`, `gst_percent` | No change. Adds GST to the booking fee and stores it separately |
| Mart commission and limits | Partly | Mart `commission_bps` (and per category), `seller_accept_hours`, `customer_cancel_until` (order stage, not a time) | No change |

## Names in your pasted block that do not exist
`booking_phone_number` is `booking_phone`. `free_waiting_minutes` and `waiting_charge_paise_per_hour` are fare table fields (per minute, not per hour). `mart_commission_percent` is Mart `commission_bps` (500 = 5%). `village_agents_enabled` does not exist.
