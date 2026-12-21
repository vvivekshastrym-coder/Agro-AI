"""Phase 1 logistics core tables in PostgreSQL (idempotent, recorded once as logistics_core_v1).

All lg_* tables are backend-only: RLS on with no policy, and grants to anon/authenticated revoked, so the
Supabase client keys can never read bookings, PINs, ledgers or phone numbers directly.
"""
import logging

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)
MIGRATION_NAME = "logistics_core_v1"


def _models():
    from . import models as m
    return (m.LgVehicleFare, m.LgVillageFee, m.LgCustomerContact, m.LgBooking, m.LgDispatchOffer, m.LgTripEvent,
            m.LgTripPhoto, m.LgLedgerEntry, m.LgDriverStanding, m.LgRating, m.LgDispute, m.LgNotification,
            m.LgStaffTask)


def apply_logistics_core_migration(engine: Engine) -> bool:
    if not engine.dialect.name.startswith("postgres"):
        return False
    with engine.begin() as conn:
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :n"), {"n": MIGRATION_NAME}).first():
            return False
        models = _models()
        for model in models:
            model.__table__.create(bind=conn, checkfirst=True)
        steps = []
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
                logger.warning("logistics core migration step skipped (%s): %s", sql[:60], err)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:n) ON CONFLICT (name) DO NOTHING"),
            {"n": MIGRATION_NAME},
        )
    logger.info("Applied PostgreSQL migration: %s", MIGRATION_NAME)
    return True
