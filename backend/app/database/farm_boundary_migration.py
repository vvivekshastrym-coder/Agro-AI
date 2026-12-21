"""Creates farm_boundaries in PostgreSQL (idempotent, recorded once). Mirrors 0024_farm_boundaries.sql.

Only the FastAPI backend reads this table: RLS is on with no policy and anon/authenticated have no grant.
Unlike best-effort steps elsewhere, a failure to lock the table rolls the whole creation back.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "farm_boundaries_v1"


def apply_farm_boundary_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from .models import FarmBoundary

    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        FarmBoundary.__table__.create(bind=conn, checkfirst=True)
        conn.exec_driver_sql('ALTER TABLE public.farm_boundaries ENABLE ROW LEVEL SECURITY')
        conn.exec_driver_sql(
            "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
            "EXECUTE 'REVOKE ALL ON public.farm_boundaries FROM anon, authenticated'; END IF; END $$"
        )
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
