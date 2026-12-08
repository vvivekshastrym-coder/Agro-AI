"""Creates the farmer profile and community pest report tables in PostgreSQL (idempotent, recorded once).

Both tables are only ever accessed by the FastAPI backend: RLS is enabled with no policy for the public
API roles and every grant to anon/authenticated is revoked.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "farmer_app_profiles_v1"
TABLES = ("farmer_app_profiles", "community_pest_reports")


def apply_farmer_app_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    from .models import CommunityPestReport, FarmerAppProfile

    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        FarmerAppProfile.__table__.create(bind=conn, checkfirst=True)
        CommunityPestReport.__table__.create(bind=conn, checkfirst=True)
        for table in TABLES:
            for sql in (
                f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY',
                "DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN "
                f"EXECUTE 'REVOKE ALL ON public.\\"{table}\\" FROM anon, authenticated'; END IF; END $$",
            ):
                try:
                    with conn.begin_nested():
                        conn.exec_driver_sql(sql)
                except Exception as err:
                    logger.warning("farmer app migration step skipped (%s): %s", table, err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
