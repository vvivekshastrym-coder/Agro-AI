"""Admin-console database hardening for PostgreSQL / Supabase (idempotent, recorded once).

What it does
------------
1. Creates `admin_mfa_factors` (encrypted TOTP secrets) without touching any existing table.
2. Locks down every admin-only / security-sensitive table: RLS on, every existing policy that grants
   the public API roles anything is dropped, and all grants are REVOKED from `anon` and
   `authenticated`. The FastAPI backend connects as the table owner (BYPASSRLS), so it is unaffected.
3. Removes the `mandi_prices_admin_write` policy: it let any signed-in Supabase user whose
   `users.role` was 'admin' write prices straight through PostgREST, bypassing the admin gate,
   MFA, the IP allow-list and the audit trail. Prices stay publicly READABLE (verified rows only).
4. Makes `admin_audit_logs` append-only at the database level: UPDATE / DELETE / TRUNCATE raise an
   error for EVERY role (including service_role and the owner). The single exception is the FK
   `ON DELETE SET NULL` that clears `actor_id` when a user is erased, which keeps the rest of the
   row byte-for-byte identical.

Never use FORCE ROW LEVEL SECURITY here: the backend is the table owner and would lose access.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "admin_security_v1"

# Tables that only the backend may ever touch. anon/authenticated get ZERO access.
ADMIN_ONLY_TABLES = (
    "users",
    "admin_users",
    "admin_audit_logs",
    "admin_access_requests",
    "admin_mfa_factors",
    "admin_departments",
    "admin_teams",
    "feature_change_requests",
    "platform_features",
    "platform_feature_history",
    "data_sources",
    "data_sync_logs",
    "data_requests",
    "agrogpt_usage_logs",
    "payment_orders",
    "payment_transactions",
    "payment_webhook_events",
    "api_rate_limits",
    "rate_limit_violations",
    "abuse_blocks",
    "driver_profiles",
    "driver_documents",
)

# Policies that must not exist (they grant the public API roles access to admin data or writes).
DROP_POLICIES = (
    ("mandi_prices", "mandi_prices_admin_write"),
)

AUDIT_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF NEW.actor_id IS NULL AND (to_jsonb(NEW) - 'actor_id') = (to_jsonb(OLD) - 'actor_id') THEN
      RETURN NEW;  -- FK ON DELETE SET NULL when a user is erased; nothing else may change
    END IF;
  END IF;
  RAISE EXCEPTION 'admin_audit_logs is append-only: % is forbidden', TG_OP USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql
"""


def _exec(conn, sql: str, label: str) -> None:
    try:
        with conn.begin_nested():
            conn.exec_driver_sql(sql)
    except Exception as err:  # one failed statement must not abort the rest of the hardening
        logger.warning("admin security migration step skipped (%s): %s", label, err)


def _table_exists(conn, name: str) -> bool:
    return bool(conn.execute(text("SELECT to_regclass(:n) IS NOT NULL"), {"n": f"public.{name}"}).scalar())


def apply_admin_security_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from .models import AdminMfaFactor

    with engine.begin() as conn:
        if conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}
        ).first():
            return False

        AdminMfaFactor.__table__.create(bind=conn, checkfirst=True)

        for table in ADMIN_ONLY_TABLES:
            if not _table_exists(conn, table):
                continue
            _exec(conn, f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY', f"rls {table}")
            _exec(
                conn,
                "DO $$ DECLARE p record; BEGIN "
                f"FOR p IN SELECT policyname FROM pg_policies WHERE schemaname='public' AND tablename='{table}' "
                "AND (roles && ARRAY['anon','authenticated','public']::name[]) LOOP "
                f"EXECUTE format('DROP POLICY IF EXISTS %I ON public.\"{table}\"', p.policyname); END LOOP; END $$",
                f"drop public policies {table}",
            )
            _exec(
                conn,
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
                f"EXECUTE 'REVOKE ALL ON public.\"{table}\" FROM anon, authenticated'; END IF; END $$",
                f"revoke {table}",
            )

        for table, policy in DROP_POLICIES:
            if _table_exists(conn, table):
                _exec(conn, f'DROP POLICY IF EXISTS "{policy}" ON public."{table}"', f"drop policy {policy}")

        if _table_exists(conn, "admin_audit_logs"):
            _exec(conn, AUDIT_FUNCTION_SQL, "audit function")
            _exec(conn, "DROP TRIGGER IF EXISTS trg_admin_audit_logs_immutable ON public.admin_audit_logs", "drop trigger")
            _exec(
                conn,
                "CREATE TRIGGER trg_admin_audit_logs_immutable BEFORE UPDATE OR DELETE ON public.admin_audit_logs "
                "FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_log_mutation()",
                "row trigger",
            )
            _exec(conn, "DROP TRIGGER IF EXISTS trg_admin_audit_logs_no_truncate ON public.admin_audit_logs", "drop truncate trigger")
            _exec(
                conn,
                "CREATE TRIGGER trg_admin_audit_logs_no_truncate BEFORE TRUNCATE ON public.admin_audit_logs "
                "FOR EACH STATEMENT EXECUTE FUNCTION public.prevent_audit_log_mutation()",
                "truncate trigger",
            )
            _exec(
                conn,
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN "
                "EXECUTE 'REVOKE UPDATE, DELETE, TRUNCATE ON public.admin_audit_logs FROM service_role'; END IF; END $$",
                "revoke service_role mutation",
            )

        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True


MIGRATION_V2 = "admin_security_v2"
# Tables the public API may READ (through RLS policies) but must never write. RLS already blocks the
# writes; revoking the grants as well means a future policy mistake cannot silently re-open them.
PUBLIC_READ_ONLY_TABLES = ("mandi_prices",)


def apply_admin_security_migration_v2(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_V2}).first():
            return False
        for table in PUBLIC_READ_ONLY_TABLES:
            if not _table_exists(conn, table):
                continue
            _exec(
                conn,
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
                f"EXECUTE 'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.\"{table}\" FROM anon, authenticated'; END IF; END $$",
                f"revoke writes {table}",
            )
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_V2},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_V2)
    return True
