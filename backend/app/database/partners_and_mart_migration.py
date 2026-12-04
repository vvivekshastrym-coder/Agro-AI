"""Single-connection PostgreSQL provisioning for Driver Network, Dual Logistics Partners,
Mandi, and Agro AI Mart (Phases 1-3) on Vercel + Supabase.

Uses ONE database connection with SAVEPOINTs (begin_nested) so NullPool on Vercel
does not open 40+ separate TLS handshakes and finishes in ~1 second.
"""
import logging
from sqlalchemy import Engine, inspect, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "partners_and_mart_v5"

COMBINED_ALTERS = [
    """ALTER TABLE mart_categories
        ADD COLUMN IF NOT EXISTS parent_id VARCHAR,
        ADD COLUMN IF NOT EXISTS local_names JSON,
        ADD COLUMN IF NOT EXISTS description TEXT,
        ADD COLUMN IF NOT EXISTS regulated BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS publishing_enabled BOOLEAN NOT NULL DEFAULT TRUE,
        ADD COLUMN IF NOT EXISTS allowed_seller_types JSON,
        ADD COLUMN IF NOT EXISTS field_set VARCHAR(30) NOT NULL DEFAULT 'common',
        ADD COLUMN IF NOT EXISTS required_fields JSON,
        ADD COLUMN IF NOT EXISTS required_documents JSON,
        ADD COLUMN IF NOT EXISTS stale_stock_hours INTEGER,
        ADD COLUMN IF NOT EXISTS returns_allowed BOOLEAN,
        ADD COLUMN IF NOT EXISTS return_window_hours INTEGER,
        ADD COLUMN IF NOT EXISTS gst_rate_bps INTEGER,
        ADD COLUMN IF NOT EXISTS hsn_code VARCHAR(10),
        ADD COLUMN IF NOT EXISTS commission_bps INTEGER,
        ADD COLUMN IF NOT EXISTS is_test BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW(),
        ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ""",
    """ALTER TABLE mart_deliveries
        ADD COLUMN IF NOT EXISTS fulfilment_mode VARCHAR(30) NOT NULL DEFAULT 'seller_delivery',
        ADD COLUMN IF NOT EXISTS pickup_address JSON,
        ADD COLUMN IF NOT EXISTS dest_address JSON,
        ADD COLUMN IF NOT EXISTS total_weight_kg DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS recommended_vehicle_type VARCHAR(60),
        ADD COLUMN IF NOT EXISTS assigned_vehicle_type VARCHAR(60),
        ADD COLUMN IF NOT EXISTS assigned_driver_id VARCHAR,
        ADD COLUMN IF NOT EXISTS assigned_driver_name VARCHAR(120),
        ADD COLUMN IF NOT EXISTS logistics_trip_id VARCHAR,
        ADD COLUMN IF NOT EXISTS proof_of_delivery_url VARCHAR(500),
        ADD COLUMN IF NOT EXISTS pod_recipient_name VARCHAR(120),
        ADD COLUMN IF NOT EXISTS pod_notes TEXT,
        ADD COLUMN IF NOT EXISTS pod_verified_at TIMESTAMPTZ""",
    """ALTER TABLE transport_companies
        ADD COLUMN IF NOT EXISTS owner_user_id VARCHAR,
        ADD COLUMN IF NOT EXISTS logo_url VARCHAR(500),
        ADD COLUMN IF NOT EXISTS registration_doc_url VARCHAR(500),
        ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
        ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE""",
    """ALTER TABLE company_fleet_vehicles
        ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
        ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR,
        ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ""",
    """ALTER TABLE company_drivers
        ADD COLUMN IF NOT EXISTS user_id VARCHAR,
        ADD COLUMN IF NOT EXISTS identity_document_url VARCHAR(500),
        ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
        ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR,
        ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE""",
    """ALTER TABLE logistics_admin_actions
        ADD COLUMN IF NOT EXISTS target_type VARCHAR(40) DEFAULT 'application',
        ADD COLUMN IF NOT EXISTS target_id VARCHAR(80)""",
    """ALTER TABLE users
        ADD COLUMN IF NOT EXISTS phone_verified_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS google_sub VARCHAR(128),
        ADD COLUMN IF NOT EXISTS auth_provider VARCHAR(40)""",
    """ALTER TABLE phone_otp_records
        ADD COLUMN IF NOT EXISTS locked_until DOUBLE PRECISION DEFAULT 0""",
]


RLS_LOCKDOWN_NAME = "backend_tables_rls_v2"
# Backend-only tables: the website and app never query these through Supabase's REST API,
# so the public (anon) and signed-in (authenticated) API roles get no access at all.
# The backend connects as the table owner, which row-level security does not restrict.
_BACKEND_ONLY_PREFIXES = (
    "mart_", "driver_", "logistics_", "individual_driver", "company_", "transport_companies",
    "phone_otp_records", "email_otp_records", "otp_provider_health",
)


def _lock_down_table(conn, table_name: str) -> None:
    """Enable row-level security and remove API-role grants for one table (Supabase)."""
    try:
        with conn.begin_nested():
            conn.exec_driver_sql(f'ALTER TABLE public."{table_name}" ENABLE ROW LEVEL SECURITY')
            conn.exec_driver_sql(
                "DO $$ BEGIN "
                "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
                f"EXECUTE 'REVOKE ALL ON public.\"{table_name}\" FROM anon, authenticated'; "
                "END IF; END $$"
            )
    except Exception as err:
        logger.warning("RLS lockdown skipped for %s: %s", table_name, err)


def _apply_rls_lockdown(engine: Engine) -> None:
    """One-time pass: lock down backend-only tables that were created without RLS."""
    with engine.begin() as conn:
        if conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"), {"name": RLS_LOCKDOWN_NAME}
        ).first():
            return
        rows = conn.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity"
        )).all()
        for (name,) in rows:
            if name.startswith(_BACKEND_ONLY_PREFIXES):
                _lock_down_table(conn, name)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": RLS_LOCKDOWN_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", RLS_LOCKDOWN_NAME)


def apply_partners_and_mart_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    applied = _provision(engine)
    try:
        _apply_rls_lockdown(engine)
    except Exception as err:
        logger.warning("RLS lockdown pass failed: %s", err)
    return applied


def _provision(engine: Engine) -> bool:
    from .connection import Base
    from . import models  # noqa: F401

    # Everything runs over ONE single pooled/unpooled connection!
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS drone_schema_migrations ("
            "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT NOW())"
        )
        already = conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"),
            {"name": MIGRATION_NAME},
        ).first()
        if already:
            return False

        existing = set(inspect(conn).get_table_names())

        for table in Base.metadata.sorted_tables:
            if table.name in existing:
                continue
            try:
                with conn.begin_nested():
                    table.create(bind=conn, checkfirst=False)
                existing.add(table.name)
                # Never leave a new table readable through Supabase's public REST API.
                _lock_down_table(conn, table.name)
            except Exception as tbl_err:
                logger.warning("Table create skipped for %s: %s", table.name, tbl_err)

        for alter_sql in COMBINED_ALTERS:
            try:
                with conn.begin_nested():
                    conn.exec_driver_sql(alter_sql)
            except Exception as alt_err:
                logger.warning("Combined ALTER skipped: %s", alt_err)

        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
