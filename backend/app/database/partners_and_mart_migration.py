"""Fast, single-pass PostgreSQL provisioning for Driver Network, Dual Logistics Partners,
Mandi, and Agro AI Mart (Phases 1-3) on Vercel + Supabase.

Avoids O(N) inspector roundtrips across 80+ tables so cold-start execution completes in < 2s.
"""
import logging
from sqlalchemy import Engine, inspect, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "partners_and_mart_v3"

TABLES_NEEDING_COLUMN_SYNC = {
    "mart_categories",
    "mart_deliveries",
    "transport_companies",
    "company_fleet_vehicles",
    "company_drivers",
    "logistics_admin_actions",
}


def _pg_default(col):
    d = col.default
    if d is None or not getattr(d, "is_scalar", False):
        return None
    v = d.arg
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return "'" + v.replace("'", "''") + "'"
    if hasattr(v, "value"):
        return "'" + str(v.value).replace("'", "''") + "'"
    return None


def apply_partners_and_mart_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False

    from .connection import Base
    from . import models  # noqa: F401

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

    # 1 query to list existing tables
    insp = inspect(engine)
    existing = set(insp.get_table_names())

    # Create only missing tables, each in its own isolated transaction
    for table in Base.metadata.sorted_tables:
        if table.name in existing:
            continue
        try:
            table.create(bind=engine, checkfirst=True)
        except Exception as tbl_err:
            logger.warning("Table create skipped for %s: %s", table.name, tbl_err)

    # Sync additive columns ONLY for the 6 tables extended in Logistics/Mart Phases 1-3
    for table in Base.metadata.sorted_tables:
        if table.name not in TABLES_NEEDING_COLUMN_SYNC or table.name not in existing:
            continue
        try:
            present = {c["name"] for c in insp.get_columns(table.name)}
        except Exception:
            continue
        for col in table.columns:
            if col.name in present:
                continue
            default = _pg_default(col)
            if not col.nullable and default is None:
                continue
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN IF NOT EXISTS "{col.name}" {col.type.compile(dialect=engine.dialect)}'
            if default is not None:
                ddl += f" DEFAULT {default}"
            try:
                with engine.begin() as conn:
                    conn.exec_driver_sql(ddl)
            except Exception as col_err:
                logger.warning("Column add skipped for %s.%s: %s", table.name, col.name, col_err)

    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
