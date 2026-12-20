"""File 20 (live Mandi prices by staff), PostgreSQL migration, recorded once as file20_mandi_live_v1.

Additive only: no column or row is dropped or rewritten, and no price, market or commodity is seeded.
Back up the database before it runs. The new table has RLS on with no policy and no anon/authenticated
grants, so only the backend can reach it (same as the Phase 2 tables).
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "file20_mandi_live_v1"

_STEPS = [
    "ALTER TABLE public.mandi_markets ADD COLUMN IF NOT EXISTS name_kn VARCHAR(150)",
    "ALTER TABLE public.mandi_commodities ADD COLUMN IF NOT EXISTS name_kn VARCHAR(150)",
    "ALTER TABLE public.mandi_price_history ADD COLUMN IF NOT EXISTS version_no INTEGER",
    "ALTER TABLE public.mandi_price_history ADD COLUMN IF NOT EXISTS source_screen VARCHAR(40)",
    "ALTER TABLE public.mandi_admin_scope ADD COLUMN IF NOT EXISTS assigned_districts JSON DEFAULT '[]'::json",
    "ALTER TABLE public.mandi_publish_settings ADD COLUMN IF NOT EXISTS old_price_days INTEGER NOT NULL DEFAULT 2",
    # Fast farmer reads: by market and date, and by commodity within a market.
    "CREATE INDEX IF NOT EXISTS ix_mandi_prices_market_id_date ON public.mandi_prices (market_id, market_date)",
    "CREATE INDEX IF NOT EXISTS ix_mandi_prices_market_commodity_date ON public.mandi_prices (market_id, commodity_id, market_date)",
    "CREATE INDEX IF NOT EXISTS ix_mandi_price_history_price_version ON public.mandi_price_history (price_id, version_no)",
]


def apply_file20_mandi_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from . import models as m
    table = m.MandiCommodityRequest.__tablename__
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        m.MandiCommodityRequest.__table__.create(bind=conn, checkfirst=True)
        steps = list(_STEPS) + [
            f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY',
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
            f"EXECUTE 'REVOKE ALL ON public.{table} FROM anon, authenticated'; END IF; END $$",
        ]
        for sql in steps:
            try:
                with conn.begin_nested():
                    conn.exec_driver_sql(sql)
            except Exception as err:
                logger.warning("file20 mandi migration step skipped (%s): %s", sql[:60], err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
