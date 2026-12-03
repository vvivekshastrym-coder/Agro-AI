"""Run the PostgreSQL startup migrations, skipping them when nothing has changed.

On Vercel every cold start imports the app, and each migration helper opens its own
database connection (NullPool means a fresh TLS handshake to Supabase each time). That
added several seconds to the first API call after a quiet period — the "Loading…" users
saw on /logistics. After a run where every migration succeeds, a fingerprint of the
migration code, SQL files and models is stored in ``drone_schema_migrations``. A later
cold start whose fingerprint matches does one query on one connection and skips the rest.
Editing any migration file, SQL file or model changes the fingerprint, so the full set
runs again automatically — no manual version bump is needed.
"""
import hashlib
import logging
from pathlib import Path

from sqlalchemy import Engine, text

logger = logging.getLogger(__name__)

_DB_DIR = Path(__file__).resolve().parent
_SQL_DIR = _DB_DIR.parents[1] / "migrations"
_FINGERPRINT_FILES = (
    _DB_DIR / "drone_migration.py",
    _DB_DIR / "diagnosis_quota_migration.py",
    _DB_DIR / "inputs_catalog_migration.py",
    _DB_DIR / "data_sources_migration.py",
    _DB_DIR / "partners_and_mart_migration.py",
    _DB_DIR / "models.py",
    _DB_DIR / "drone_models.py",
    _DB_DIR / "startup_migrations.py",
)


def _fingerprint() -> str:
    h = hashlib.sha256()
    files = list(_FINGERPRINT_FILES) + sorted(_SQL_DIR.glob("*.sql"))
    for path in files:
        h.update(path.name.encode())
        try:
            h.update(path.read_bytes())
        except OSError:
            h.update(b"<missing>")
    return "startup_bundle_" + h.hexdigest()[:24]


def _already_current(engine: Engine, marker: str) -> bool:
    try:
        with engine.connect() as conn:
            return conn.execute(
                text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"), {"name": marker}
            ).first() is not None
    except Exception:  # table missing on a brand-new database, or a transient error
        return False


def run_startup_migrations(engine: Engine) -> None:
    if not engine.dialect.name.startswith("postgres"):
        return
    marker = _fingerprint()
    if _already_current(engine, marker):
        logger.info("PostgreSQL schema up to date (%s); startup migrations skipped.", marker)
        return

    ok = True
    try:
        from .drone_migration import apply_drone_migration
        apply_drone_migration(engine)
        from .diagnosis_quota_migration import apply_diagnosis_quota_migration
        apply_diagnosis_quota_migration(engine)
        from .inputs_catalog_migration import apply_inputs_catalog_migration
        apply_inputs_catalog_migration(engine)
        from .data_sources_migration import apply_data_sources_migration
        apply_data_sources_migration(engine)
    except Exception as err:
        ok = False
        logger.warning("PostgreSQL schema initialization notice: %s", err)
    try:
        from .partners_and_mart_migration import apply_partners_and_mart_migration
        apply_partners_and_mart_migration(engine)
    except Exception as err:
        ok = False
        logger.warning("Partners & Mart PostgreSQL migration notice: %s", err)

    if not ok:
        return  # leave the marker unset so the next cold start tries again
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                {"name": marker},
            )
    except Exception as err:
        logger.warning("Could not record startup migration marker: %s", err)
