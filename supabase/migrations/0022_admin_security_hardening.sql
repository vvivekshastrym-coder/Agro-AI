-- 0022_admin_security_hardening.sql
-- Mirrors backend/app/database/admin_security_migration.py (which applies this automatically once at
-- backend startup and records it as "admin_security_v1"). Safe to run manually; fully idempotent.
--
-- The FastAPI backend connects as the table owner (BYPASSRLS), so none of this affects it.
-- NEVER add FORCE ROW LEVEL SECURITY to these tables: it would lock the backend out too.

BEGIN;

-- 1. Encrypted TOTP factors (secret is Fernet-encrypted by the backend; never readable via the API)
CREATE TABLE IF NOT EXISTS public.admin_mfa_factors (
  user_id        TEXT PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
  secret_enc     TEXT NOT NULL,
  enrolled_at    TIMESTAMPTZ,
  last_used_step INTEGER NOT NULL DEFAULT 0,
  created_at     TIMESTAMPTZ DEFAULT NOW()
);

-- 2. anon / authenticated get ZERO access to admin-only and security-sensitive tables.
--    RLS on + no policy for the public API roles = default deny; REVOKE removes the grants as well.
DO $$
DECLARE
  t text;
  p record;
  tables text[] := ARRAY[
    'users','admin_users','admin_audit_logs','admin_access_requests','admin_mfa_factors',
    'admin_departments','admin_teams','feature_change_requests','platform_features',
    'platform_feature_history','data_sources','data_sync_logs','data_requests',
    'agrogpt_usage_logs','payment_orders','payment_transactions','payment_webhook_events',
    'api_rate_limits','rate_limit_violations','abuse_blocks','driver_profiles','driver_documents'
  ];
BEGIN
  FOREACH t IN ARRAY tables LOOP
    IF to_regclass('public.' || t) IS NULL THEN CONTINUE; END IF;
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    FOR p IN SELECT policyname FROM pg_policies
             WHERE schemaname = 'public' AND tablename = t
               AND roles && ARRAY['anon','authenticated','public']::name[]
    LOOP
      EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', p.policyname, t);
    END LOOP;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
      EXECUTE format('REVOKE ALL ON public.%I FROM anon, authenticated', t);
    END IF;
  END LOOP;
END $$;

-- 3. Mandi prices stay publicly READABLE (verified rows only) but are never writable through the
--    public API. The old policy let any signed-in user whose users.role = 'admin' write prices via
--    PostgREST, bypassing the admin gate, MFA, IP allow-list and audit trail.
DROP POLICY IF EXISTS mandi_prices_admin_write ON public.mandi_prices;

-- 4. admin_audit_logs is APPEND-ONLY for every role, including service_role and the table owner.
--    INSERT happens only from the backend. The one tolerated UPDATE is the FK "ON DELETE SET NULL"
--    that blanks actor_id when a user is erased; every other column must stay identical.
CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.actor_id IS NULL AND (to_jsonb(NEW) - 'actor_id') = (to_jsonb(OLD) - 'actor_id') THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION 'admin_audit_logs is append-only: % is forbidden', TG_OP
    USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_admin_audit_logs_immutable ON public.admin_audit_logs;
CREATE TRIGGER trg_admin_audit_logs_immutable
  BEFORE UPDATE OR DELETE ON public.admin_audit_logs
  FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_log_mutation();

DROP TRIGGER IF EXISTS trg_admin_audit_logs_no_truncate ON public.admin_audit_logs;
CREATE TRIGGER trg_admin_audit_logs_no_truncate
  BEFORE TRUNCATE ON public.admin_audit_logs
  FOR EACH STATEMENT EXECUTE FUNCTION public.prevent_audit_log_mutation();

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
    REVOKE UPDATE, DELETE, TRUNCATE ON public.admin_audit_logs FROM service_role;
  END IF;
END $$;

INSERT INTO public.drone_schema_migrations (name) VALUES ('admin_security_v1') ON CONFLICT (name) DO NOTHING;

COMMIT;

-- Verification (run manually; each should return zero rows / the expected result):
--   SELECT tablename FROM pg_tables t WHERE schemaname='public' AND NOT rowsecurity;       -- tables without RLS
--   SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants
--     WHERE grantee IN ('anon','authenticated') AND table_name IN ('users','admin_users','admin_audit_logs','admin_mfa_factors');
--   -- as any role: UPDATE public.admin_audit_logs SET action='x';   → ERROR: admin_audit_logs is append-only
