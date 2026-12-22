"""File 22 subscription plans migration (idempotent, recorded once as subscription_v1).

Adds Kannada/hidden/sort/add-on columns to plan versions, environment + source order to subscriptions and plan
orders, and four backend-only tables (credit holds, append-only payment ledger, renewal reminders, plan approval
requests). Every new table has RLS on and no policy; anon/authenticated grants are revoked.

BACK UP THE DATABASE BEFORE THE FIRST RUN ON PRODUCTION. Nothing here deletes or rewrites existing rows.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "subscription_v1"
TABLES = ("plan_credit_holds", "payment_ledger", "subscription_reminders", "plan_approval_requests")

COLUMN_STEPS = (
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS name_kn VARCHAR(120)",
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS description_kn TEXT",
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS hidden BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS sort_order INTEGER NOT NULL DEFAULT 100",
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS is_addon BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE public.subscription_plan_versions ADD COLUMN IF NOT EXISTS is_popular BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE public.user_subscriptions ADD COLUMN IF NOT EXISTS environment VARCHAR(12)",
    "ALTER TABLE public.user_subscriptions ADD COLUMN IF NOT EXISTS source_order_id VARCHAR",
    "ALTER TABLE public.payment_orders ADD COLUMN IF NOT EXISTS environment VARCHAR(12)",
)


def apply_subscription_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from .models import PaymentLedgerEntry, PlanApprovalRequest, PlanCreditHold, SubscriptionReminder

    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        for model in (PlanCreditHold, PaymentLedgerEntry, SubscriptionReminder, PlanApprovalRequest):
            model.__table__.create(bind=conn, checkfirst=True)
        steps = list(COLUMN_STEPS)
        for table in TABLES:
            steps.append(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')
            steps.append(
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
                f"EXECUTE 'REVOKE ALL ON public.{table} FROM anon, authenticated'; END IF; END $$"
            )
        # The ledger is append-only: block UPDATE and DELETE at the database level.
        steps.append(
            "CREATE OR REPLACE FUNCTION public.payment_ledger_append_only() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'payment_ledger is append-only'; END; $$ LANGUAGE plpgsql"
        )
        steps.append("DROP TRIGGER IF EXISTS payment_ledger_no_change ON public.payment_ledger")
        steps.append(
            "CREATE TRIGGER payment_ledger_no_change BEFORE UPDATE OR DELETE ON public.payment_ledger "
            "FOR EACH ROW EXECUTE FUNCTION public.payment_ledger_append_only()"
        )
        for sql in steps:
            try:
                with conn.begin_nested():
                    conn.exec_driver_sql(sql)
            except Exception as err:
                logger.warning("subscription migration step skipped (%s): %s", sql[:70], err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
