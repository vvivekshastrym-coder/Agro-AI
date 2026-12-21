-- Logistics: how the farmer will pay the driver, and who to call at pickup and drop. Additive.
-- The application applies the same statement itself (logistics_sync_v1). 0025 is used by the Mart branch.
--
-- Rollback:
--   ALTER TABLE public.lg_bookings DROP COLUMN IF EXISTS payment_method,
--     DROP COLUMN IF EXISTS pickup_contact, DROP COLUMN IF EXISTS drop_contact;

ALTER TABLE public.lg_bookings
    ADD COLUMN IF NOT EXISTS payment_method VARCHAR(4),
    ADD COLUMN IF NOT EXISTS pickup_contact VARCHAR(120),
    ADD COLUMN IF NOT EXISTS drop_contact VARCHAR(120);
