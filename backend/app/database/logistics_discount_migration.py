"""Adds the first-bookings discount column. Mirrors 0031_logistics_first_booking_discount.sql."""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "logistics_discount_v1"


def apply_logistics_discount_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        conn.exec_driver_sql(
            "ALTER TABLE public.lg_bookings ADD COLUMN IF NOT EXISTS discount_paise INTEGER NOT NULL DEFAULT 0")
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
