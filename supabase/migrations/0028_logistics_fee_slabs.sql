-- Booking confirmation fee by distance slabs, village list with optional fixed fee, locked quote, append-only fee ledger.
-- Additive: no data is deleted. Existing village fee rows stay and now act as fixed-fee overrides.
-- The application applies the same statements itself (logistics_fee_slabs_v1).
--
-- Rollback (see supabase/rollbacks/0028_logistics_fee_slabs_rollback.sql).

ALTER TABLE public.lg_village_fees ALTER COLUMN fee_paise DROP NOT NULL;
ALTER TABLE public.lg_village_fees
    ADD COLUMN IF NOT EXISTS taluk VARCHAR(80),
    ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS effective_from TIMESTAMPTZ;

CREATE TABLE IF NOT EXISTS public.lg_fee_slabs (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    from_km INTEGER NOT NULL,
    to_km INTEGER,
    fee_paise INTEGER NOT NULL CHECK (fee_paise > 0),
    step_paise INTEGER,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    effective_from TIMESTAMPTZ NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS ix_lg_fee_slabs_version ON public.lg_fee_slabs (version);

CREATE TABLE IF NOT EXISTS public.lg_fee_ledger (
    id TEXT PRIMARY KEY,
    booking_id TEXT REFERENCES public.lg_bookings(id) ON DELETE SET NULL,
    kind VARCHAR(12) NOT NULL CHECK (kind IN ('receipt', 'refund')),
    amount_paise INTEGER NOT NULL,
    reference VARCHAR(80),
    reverses_id TEXT,
    recorded_by TEXT NOT NULL,
    approved_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK ((kind = 'receipt' AND amount_paise > 0) OR (kind = 'refund' AND amount_paise < 0 AND approved_by IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS ix_lg_fee_ledger_booking ON public.lg_fee_ledger (booking_id);

CREATE OR REPLACE FUNCTION public.lg_fee_ledger_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'The fee ledger is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS lg_fee_ledger_no_change ON public.lg_fee_ledger;
CREATE TRIGGER lg_fee_ledger_no_change BEFORE UPDATE OR DELETE ON public.lg_fee_ledger
    FOR EACH ROW EXECUTE FUNCTION public.lg_fee_ledger_append_only();

ALTER TABLE public.lg_fee_slabs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.lg_fee_ledger ENABLE ROW LEVEL SECURITY;

ALTER TABLE public.lg_bookings
    ADD COLUMN IF NOT EXISTS distance_source VARCHAR(10),
    ADD COLUMN IF NOT EXISTS fee_rule_type VARCHAR(10),
    ADD COLUMN IF NOT EXISTS fee_rule_id TEXT,
    ADD COLUMN IF NOT EXISTS fee_distance_km INTEGER,
    ADD COLUMN IF NOT EXISTS fee_gst_paise INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS refund_due_paise INTEGER NOT NULL DEFAULT 0;
