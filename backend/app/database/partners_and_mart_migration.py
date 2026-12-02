"""Idempotently provision Driver Network, Dual Logistics Partners, Mandi, and Agro AI Mart
(Phases 1-3) tables and additive columns on managed PostgreSQL / Supabase deployments.
"""
import logging
from sqlalchemy import Engine, inspect, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "partners_and_mart_v2"


def apply_partners_and_mart_migration(engine: Engine) -> bool:
    if engine.dialect.name != "postgresql":
        return False

    from .connection import Base
    from . import models  # noqa: F401
    from .schema_sync import sync_missing_columns

    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-partners-mart-v2"})
        conn.exec_driver_sql(
            "CREATE TABLE IF NOT EXISTS drone_schema_migrations ("
            "name VARCHAR(120) PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT NOW())"
        )
        already = conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"),
            {"name": MIGRATION_NAME},
        ).first()
        if already:
            return False

    # Create each missing table in its own isolated transaction so one legacy constraint
    # never aborts the entire PostgreSQL DDL batch.
    existing = set(inspect(engine).get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name in existing:
            continue
        try:
            table.create(bind=engine, checkfirst=True)
        except Exception as tbl_err:
            logger.warning("Isolated table.create skipped %s: %s", table.name, tbl_err)

    # Sync additive columns in isolated per-column transactions
    sync_missing_columns(engine, Base.metadata)

    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
