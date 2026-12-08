"""Phase 2 tables in PostgreSQL (idempotent, recorded once as phase2_content_mandi_v1).

New backend-only tables: RLS on with no policy, grants to anon/authenticated revoked, so the Supabase client
keys cannot read or write them directly. Columns added to existing tables (mandi_prices, government_schemes)
are added by the additive schema sync and by ensure_mandi_manual_schema; they are repeated here so the
migration alone is enough.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "phase2_content_mandi_v1"


def _models():
    from . import models as m
    return (m.MandiPublishSettings, m.SchemeOutdatedReport, m.SiteContent)


_COLUMNS = [
    "ALTER TABLE public.mandi_prices ADD COLUMN IF NOT EXISTS hold_reason TEXT",
    "ALTER TABLE public.mandi_prices ADD COLUMN IF NOT EXISTS direct_publish BOOLEAN NOT NULL DEFAULT FALSE",
    "ALTER TABLE public.mandi_prices ADD COLUMN IF NOT EXISTS bulk_batch_id VARCHAR(40)",
    "CREATE INDEX IF NOT EXISTS ix_mandi_prices_bulk_batch_id ON public.mandi_prices (bulk_batch_id)",
    "ALTER TABLE public.government_schemes ADD COLUMN IF NOT EXISTS official_source_url VARCHAR(500)",
    "ALTER TABLE public.government_schemes ADD COLUMN IF NOT EXISTS last_verified_at TIMESTAMPTZ",
    "ALTER TABLE public.government_schemes ADD COLUMN IF NOT EXISTS last_verified_by VARCHAR",
]


def apply_phase2_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        models = _models()
        for model in models:
            model.__table__.create(bind=conn, checkfirst=True)
        steps = list(_COLUMNS)
        for model in models:
            table = model.__tablename__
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
                logger.warning("phase 2 migration step skipped (%s): %s", sql[:60], err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
