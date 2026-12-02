-- Agro AI Mart Phase 3 — Settlements, Delivery Fulfilment & Logistics Hand-off, Disputes & Analytics
-- Additive to 0018 (Phase 1) and 0019 (Phase 2).

-- 1. Extend mart_deliveries with fulfilment mode, logistics hand-off, weight & PoD
ALTER TABLE public.mart_deliveries
    ADD COLUMN IF NOT EXISTS fulfilment_mode VARCHAR(30) NOT NULL DEFAULT 'seller_delivery',
    ADD COLUMN IF NOT EXISTS pickup_address JSONB NULL,
    ADD COLUMN IF NOT EXISTS dest_address JSONB NULL,
    ADD COLUMN IF NOT EXISTS total_weight_kg DOUBLE PRECISION NULL,
    ADD COLUMN IF NOT EXISTS recommended_vehicle_type VARCHAR(60) NULL,
    ADD COLUMN IF NOT EXISTS assigned_vehicle_type VARCHAR(60) NULL,
    ADD COLUMN IF NOT EXISTS assigned_driver_id TEXT NULL,
    ADD COLUMN IF NOT EXISTS assigned_driver_name VARCHAR(120) NULL,
    ADD COLUMN IF NOT EXISTS logistics_trip_id TEXT NULL,
    ADD COLUMN IF NOT EXISTS proof_of_delivery_url VARCHAR(500) NULL,
    ADD COLUMN IF NOT EXISTS pod_recipient_name VARCHAR(120) NULL,
    ADD COLUMN IF NOT EXISTS pod_notes TEXT NULL,
    ADD COLUMN IF NOT EXISTS pod_verified_at TIMESTAMPTZ NULL;

-- 2. Seller settlement ledger (never auto-pay without explicit admin approval)
CREATE TABLE IF NOT EXISTS public.mart_seller_settlements (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    settlement_number VARCHAR(30) UNIQUE NOT NULL,
    seller_id TEXT NOT NULL REFERENCES public.mart_sellers(id) ON DELETE CASCADE,
    order_id TEXT UNIQUE NOT NULL REFERENCES public.mart_customer_orders(id) ON DELETE CASCADE,
    payment_id TEXT NULL REFERENCES public.mart_payments(id) ON DELETE SET NULL,
    payment_method VARCHAR(12) NOT NULL DEFAULT 'online',
    gross_paise INTEGER NOT NULL CHECK (gross_paise >= 0),
    commission_paise INTEGER NOT NULL DEFAULT 0 CHECK (commission_paise >= 0),
    tds_tcs_paise INTEGER NOT NULL DEFAULT 0 CHECK (tds_tcs_paise >= 0),
    refund_deducted_paise INTEGER NOT NULL DEFAULT 0 CHECK (refund_deducted_paise >= 0),
    net_payout_paise INTEGER NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'pending_delivery'
        CHECK (status IN ('pending_delivery', 'eligible', 'approved', 'released', 'held', 'disputed', 'reversed', 'recorded_pod')),
    hold_reason TEXT NULL,
    approved_by TEXT NULL,
    approved_at TIMESTAMPTZ NULL,
    released_by TEXT NULL,
    released_at TIMESTAMPTZ NULL,
    payout_reference VARCHAR(120) NULL,
    notes TEXT NULL,
    is_test BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.mart_settlement_events (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    settlement_id TEXT NOT NULL REFERENCES public.mart_seller_settlements(id) ON DELETE CASCADE,
    from_status VARCHAR(24) NULL,
    to_status VARCHAR(24) NOT NULL,
    actor_id TEXT NULL,
    actor_type VARCHAR(20) NOT NULL,
    reason TEXT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 3. Disputes & escalated refund/quality complaints
CREATE TABLE IF NOT EXISTS public.mart_disputes (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    dispute_number VARCHAR(30) UNIQUE NOT NULL,
    order_id TEXT NOT NULL REFERENCES public.mart_customer_orders(id) ON DELETE CASCADE,
    customer_id TEXT NOT NULL,
    seller_id TEXT NOT NULL REFERENCES public.mart_sellers(id) ON DELETE CASCADE,
    ticket_id TEXT NULL REFERENCES public.mart_support_tickets(id) ON DELETE SET NULL,
    category VARCHAR(30) NOT NULL,
    description TEXT NOT NULL,
    evidence_urls JSONB DEFAULT '[]'::jsonb,
    claimed_amount_paise INTEGER NOT NULL DEFAULT 0 CHECK (claimed_amount_paise >= 0),
    approved_refund_paise INTEGER NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'under_review', 'seller_responded', 'resolved_refund', 'resolved_rejected', 'closed')),
    seller_response TEXT NULL,
    admin_resolution_notes TEXT NULL,
    resolved_by TEXT NULL,
    resolved_at TIMESTAMPTZ NULL,
    refund_id TEXT NULL REFERENCES public.mart_refunds(id) ON DELETE SET NULL,
    is_test BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.mart_dispute_messages (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    dispute_id TEXT NOT NULL REFERENCES public.mart_disputes(id) ON DELETE CASCADE,
    author_id TEXT NULL,
    author_type VARCHAR(20) NOT NULL,
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- 4. Insert-only enforcement on audit/event tables
CREATE OR REPLACE FUNCTION public.mart_block_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Insert-only table: UPDATE and DELETE are forbidden.';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_mart_settlement_events_immutable ON public.mart_settlement_events;
CREATE TRIGGER trg_mart_settlement_events_immutable
    BEFORE UPDATE OR DELETE ON public.mart_settlement_events
    FOR EACH ROW EXECUTE FUNCTION public.mart_block_mutation();

DROP TRIGGER IF EXISTS trg_mart_dispute_messages_immutable ON public.mart_dispute_messages;
CREATE TRIGGER trg_mart_dispute_messages_immutable
    BEFORE UPDATE OR DELETE ON public.mart_dispute_messages
    FOR EACH ROW EXECUTE FUNCTION public.mart_block_mutation();

-- 5. RLS (default deny; backend service role / verified owners only)
ALTER TABLE public.mart_seller_settlements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mart_settlement_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mart_disputes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.mart_dispute_messages ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS mart_settlements_seller_read ON public.mart_seller_settlements;
CREATE POLICY mart_settlements_seller_read ON public.mart_seller_settlements
    FOR SELECT USING (
        EXISTS (
            SELECT 1 FROM public.mart_sellers s
            WHERE s.id = seller_id AND s.user_id = auth.uid()::text
        )
    );

DROP POLICY IF EXISTS mart_disputes_party_read ON public.mart_disputes;
CREATE POLICY mart_disputes_party_read ON public.mart_disputes
    FOR SELECT USING (
        customer_id = auth.uid()::text
        OR EXISTS (
            SELECT 1 FROM public.mart_sellers s
            WHERE s.id = seller_id AND s.user_id = auth.uid()::text
        )
    );
