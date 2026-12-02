"""Idempotently provision Driver Network, Dual Logistics Partners, Mandi, and Agro AI Mart
(Phases 1-3) tables and additive columns on managed PostgreSQL / Supabase deployments.
"""
import logging
from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "partners_and_mart_v1"


def apply_partners_and_mart_migration(engine: Engine) -> bool:
    if engine.dialect.name != "postgresql":
        return False

    from .connection import Base
    from . import models  # noqa: F401
    from .schema_sync import sync_missing_columns

    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-partners-mart-v1"})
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

    # Create any missing tables (checkfirst=True by default) and sync additive columns
    Base.metadata.create_all(bind=engine)
    sync_missing_columns(engine, Base.metadata)

    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
