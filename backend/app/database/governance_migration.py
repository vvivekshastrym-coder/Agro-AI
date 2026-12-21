"""Phase 0 governance tables in PostgreSQL (idempotent, recorded once as governance_v1).

Creates the role-permission table, the maker-checker queue, platform settings, AI usage counters, admin alerts
and "Notify me" interest records; adds admin_users.regions; moves the free diagnosis default from 10 to 3 only
where nobody has changed it yet. Every table is backend-only: RLS on, no policy, grants to anon/authenticated
revoked.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "governance_v1"
TABLES = (
    "admin_role_permissions",
    "admin_pending_changes",
    "platform_settings",
    "ai_usage_counters",
    "admin_alerts",
    "feature_interest",
)


def apply_governance_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from .models import AdminAlert, AdminRolePermission, AiUsageCounter, FeatureInterest, PendingChange, PlatformSetting

    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        for model in (AdminRolePermission, PendingChange, PlatformSetting, AiUsageCounter, AdminAlert, FeatureInterest):
            model.__table__.create(bind=conn, checkfirst=True)
        steps = [
            "ALTER TABLE public.admin_users ADD COLUMN IF NOT EXISTS regions JSON",
            "UPDATE public.diagnosis_quota_config SET daily_limit = 3 WHERE daily_limit = 10",
        ]
        for table in TABLES:
            steps.append(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
            steps.append(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
                f"EXECUTE 'REVOKE ALL ON public.{table} FROM anon, authenticated'; END IF; END $$"
            )
        for sql in steps:
            try:
                with conn.begin_nested():
                    conn.exec_driver_sql(sql)
            except Exception as err:
                logger.warning("governance migration step skipped (%s): %s", sql[:60], err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
