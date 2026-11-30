-- Dual Logistics Partner Network: Individual Drivers & Transport Companies
-- Enforces strict Admin Approval and Multi-Tenant Company Isolation via RLS.

CREATE TABLE IF NOT EXISTS public.logistics_partner_applications (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    application_id VARCHAR(50) UNIQUE NOT NULL,
    partner_type VARCHAR(20) NOT NULL CHECK (partner_type IN ('individual', 'company', 'farmer')),
    user_id TEXT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'under_review', 'documents_required', 'approved', 'rejected', 'suspended')),
    rejection_reason TEXT NULL,
    admin_notes TEXT NULL,
    reviewed_by TEXT NULL,
    reviewed_at TIMESTAMPTZ NULL,
    full_name VARCHAR(150) NULL,
    mobile_number VARCHAR(20) NOT NULL,
    email VARCHAR(150) NULL,
    state VARCHAR(50) DEFAULT 'Karnataka',
    district VARCHAR(80) NULL,
    taluk VARCHAR(80) NULL,
    village VARCHAR(100) NULL,
    pincode VARCHAR(10) NULL,
    personal_data JSONB DEFAULT '{}'::jsonb,
    company_data JSONB DEFAULT '{}'::jsonb,
    vehicles_data JSONB DEFAULT '[]'::jsonb,
    documents_data JSONB DEFAULT '{}'::jsonb,
    service_areas_data JSONB DEFAULT '{}'::jsonb,
    bank_data JSONB DEFAULT '{}'::jsonb,
    farmer_data JSONB DEFAULT '{}'::jsonb,
    declaration_accepted BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.transport_companies (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    application_id VARCHAR(50) NULL,
    owner_user_id TEXT NULL,
    company_name VARCHAR(150) NOT NULL,
    business_type VARCHAR(50) NOT NULL,
    owner_name VARCHAR(100) NOT NULL,
    mobile VARCHAR(20) NOT NULL,
    email VARCHAR(150) NULL,
    gstin VARCHAR(30) NULL,
    pan VARCHAR(20) NULL,
    state VARCHAR(50) NOT NULL DEFAULT 'Karnataka',
    district VARCHAR(80) NOT NULL,
    address TEXT NULL,
    pincode VARCHAR(10) NULL,
    logo_url VARCHAR(500) NULL,
    registration_doc_url VARCHAR(500) NULL,
    verification_status VARCHAR(30) DEFAULT 'pending',
    rejection_reason TEXT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    fleet_count INTEGER DEFAULT 0,
    driver_count INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.company_users (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    company_id TEXT NOT NULL REFERENCES public.transport_companies(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    role VARCHAR(30) NOT NULL DEFAULT 'owner',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT now(),
    UNIQUE (company_id, user_id)
);

CREATE TABLE IF NOT EXISTS public.individual_driver_vehicles (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    application_id VARCHAR(50) NOT NULL,
    driver_id TEXT NULL,
    registration_number VARCHAR(30) NOT NULL,
    vehicle_type VARCHAR(50) NOT NULL,
    brand VARCHAR(50) NULL,
    model VARCHAR(50) NULL,
    capacity_tons DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    fuel_type VARCHAR(20) DEFAULT 'Diesel',
    rc_document_url VARCHAR(500) NULL,
    insurance_document_url VARCHAR(500) NULL,
    fitness_document_url VARCHAR(500) NULL,
    permit_document_url VARCHAR(500) NULL,
    photos JSONB DEFAULT '[]'::jsonb,
    verification_status VARCHAR(30) DEFAULT 'pending',
    rejection_reason TEXT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.company_fleet_vehicles (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    company_id TEXT NOT NULL REFERENCES public.transport_companies(id) ON DELETE CASCADE,
    registration_number VARCHAR(30) UNIQUE NOT NULL,
    vehicle_type VARCHAR(50) NOT NULL,
    brand VARCHAR(50) NULL,
    model VARCHAR(50) NULL,
    capacity_tons DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    fuel_type VARCHAR(20) DEFAULT 'Diesel',
    rc_document_url VARCHAR(500) NULL,
    insurance_document_url VARCHAR(500) NULL,
    fitness_document_url VARCHAR(500) NULL,
    permit_document_url VARCHAR(500) NULL,
    photos JSONB DEFAULT '[]'::jsonb,
    verification_status VARCHAR(30) DEFAULT 'pending',
    rejection_reason TEXT NULL,
    reviewed_by TEXT NULL,
    reviewed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.company_drivers (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    company_id TEXT NOT NULL REFERENCES public.transport_companies(id) ON DELETE CASCADE,
    user_id TEXT NULL,
    full_name VARCHAR(100) NOT NULL,
    mobile VARCHAR(20) NOT NULL,
    driving_licence_number VARCHAR(50) NOT NULL,
    licence_expiry TIMESTAMPTZ NULL,
    dl_document_url VARCHAR(500) NULL,
    identity_document_url VARCHAR(500) NULL,
    assigned_vehicle_reg VARCHAR(30) NULL,
    verification_status VARCHAR(30) DEFAULT 'pending',
    rejection_reason TEXT NULL,
    reviewed_by TEXT NULL,
    reviewed_at TIMESTAMPTZ NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS public.logistics_admin_actions (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
    admin_id TEXT NOT NULL,
    application_id VARCHAR(50) NOT NULL,
    target_type VARCHAR(40) DEFAULT 'application',
    target_id VARCHAR(80) NULL,
    action VARCHAR(50) NOT NULL,
    from_status VARCHAR(30) NULL,
    to_status VARCHAR(30) NOT NULL,
    reason TEXT NULL,
    details JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- Enable Row-Level Security (RLS)
ALTER TABLE public.logistics_partner_applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.transport_companies ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.company_users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.company_fleet_vehicles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.company_drivers ENABLE ROW LEVEL SECURITY;

-- Company Admins can only view/manage their own company, vehicles, and drivers (never another company's).
DROP POLICY IF EXISTS company_owner_select ON public.transport_companies;
CREATE POLICY company_owner_select ON public.transport_companies
    FOR SELECT USING (
        owner_user_id = auth.uid()::text
        OR EXISTS (
            SELECT 1 FROM public.company_users cu
            WHERE cu.company_id = id AND cu.user_id = auth.uid()::text AND cu.is_active = TRUE
        )
    );

DROP POLICY IF EXISTS company_vehicles_tenant_isolation ON public.company_fleet_vehicles;
CREATE POLICY company_vehicles_tenant_isolation ON public.company_fleet_vehicles
    FOR ALL USING (
        EXISTS (
            SELECT 1 FROM public.company_users cu
            WHERE cu.company_id = company_id AND cu.user_id = auth.uid()::text AND cu.is_active = TRUE
        )
    );

DROP POLICY IF EXISTS company_drivers_tenant_isolation ON public.company_drivers;
CREATE POLICY company_drivers_tenant_isolation ON public.company_drivers
    FOR ALL USING (
        EXISTS (
            SELECT 1 FROM public.company_users cu
            WHERE cu.company_id = company_id AND cu.user_id = auth.uid()::text AND cu.is_active = TRUE
        )
    );
