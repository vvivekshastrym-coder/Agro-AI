-- Rollback for 0028. Run only if no fee has been received through the new ledger (it is the record of money).
-- Take a dump first. Village rows with a NULL fee must be removed or given a fee before NOT NULL is restored.
DROP TRIGGER IF EXISTS lg_fee_ledger_no_change ON public.lg_fee_ledger;
DROP FUNCTION IF EXISTS public.lg_fee_ledger_append_only();
-- DROP TABLE public.lg_fee_ledger;   -- only after exporting it
-- DROP TABLE public.lg_fee_slabs;
ALTER TABLE public.lg_bookings
    DROP COLUMN IF EXISTS distance_source, DROP COLUMN IF EXISTS fee_rule_type, DROP COLUMN IF EXISTS fee_rule_id,
    DROP COLUMN IF EXISTS fee_distance_km, DROP COLUMN IF EXISTS fee_gst_paise, DROP COLUMN IF EXISTS refund_due_paise;
ALTER TABLE public.lg_village_fees DROP COLUMN IF EXISTS taluk, DROP COLUMN IF EXISTS active, DROP COLUMN IF EXISTS effective_from;
-- UPDATE public.lg_village_fees SET fee_paise = 0 WHERE fee_paise IS NULL;  ALTER TABLE ... SET NOT NULL;
