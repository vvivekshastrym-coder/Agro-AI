-- 0021_otp_verification_and_linking.sql
-- Adds separate phone/email verification timestamps, Google identity tracking,
-- 6-digit Email OTP records, lockout windows, and real OTP provider health telemetry.

ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS phone_verified_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS google_sub VARCHAR(128),
    ADD COLUMN IF NOT EXISTS auth_provider VARCHAR(40);

CREATE INDEX IF NOT EXISTS ix_users_google_sub ON public.users (google_sub);

ALTER TABLE public.phone_otp_records
    ADD COLUMN IF NOT EXISTS locked_until DOUBLE PRECISION DEFAULT 0;

CREATE TABLE IF NOT EXISTS public.email_otp_records (
    email VARCHAR(255) PRIMARY KEY,
    otp_hash VARCHAR(128) NOT NULL,
    expires_at DOUBLE PRECISION NOT NULL,
    last_sent_at DOUBLE PRECISION NOT NULL,
    send_count INTEGER NOT NULL DEFAULT 1,
    window_start DOUBLE PRECISION NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    locked_until DOUBLE PRECISION DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_email_otp_records_expires_at ON public.email_otp_records (expires_at);

CREATE TABLE IF NOT EXISTS public.otp_provider_health (
    channel VARCHAR(20) PRIMARY KEY,
    total_sends INTEGER NOT NULL DEFAULT 0,
    total_successes INTEGER NOT NULL DEFAULT 0,
    total_failures INTEGER NOT NULL DEFAULT 0,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    degraded_until DOUBLE PRECISION NOT NULL DEFAULT 0,
    last_error_code VARCHAR(64),
    last_success_at TIMESTAMPTZ,
    last_failure_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

-- Backend-only OTP tables: enable RLS and revoke direct client access
ALTER TABLE public.phone_otp_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.email_otp_records ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.otp_provider_health ENABLE ROW LEVEL SECURITY;

DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON public.phone_otp_records FROM anon, authenticated;
        REVOKE ALL ON public.email_otp_records FROM anon, authenticated;
        REVOKE ALL ON public.otp_provider_health FROM anon, authenticated;
    END IF;
END $$;
