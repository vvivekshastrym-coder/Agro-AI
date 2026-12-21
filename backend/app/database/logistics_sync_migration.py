"""Adds the booking fields of the synced logistics screens. Mirrors 0026_logistics_booking_contacts.sql."""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "logistics_sync_v1"


def apply_logistics_sync_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        conn.exec_driver_sql("""ALTER TABLE public.lg_bookings
    ADD COLUMN IF NOT EXISTS payment_method VARCHAR(4),
    ADD COLUMN IF NOT EXISTS pickup_contact VARCHAR(120),
    ADD COLUMN IF NOT EXISTS drop_contact VARCHAR(120)""")
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
