-- 0023_mandi_prices_public_read_only.sql
-- Mirrors admin_security_v2 in backend/app/database/admin_security_migration.py (auto-applied once at startup).
-- RLS already blocks anon/authenticated writes to mandi_prices; this also removes the table-level grants
-- so prices stay read-only for the public API even if a permissive policy is added by mistake.
BEGIN;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.mandi_prices FROM anon, authenticated;
INSERT INTO public.drone_schema_migrations (name) VALUES ('admin_security_v2') ON CONFLICT (name) DO NOTHING;
COMMIT;
