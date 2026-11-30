"""Apply the additive verified-inputs catalog migration on managed PostgreSQL."""
from pathlib import Path
import re

from sqlalchemy import Engine, text

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "verified_inputs_catalog.sql"
MIGRATION_NAME = "verified_inputs_catalog_v1"
CROP_MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "inputs_catalog_crop_filter.sql"
CROP_MIGRATION_NAME = "inputs_catalog_crop_filter_v2"
AVAILABILITY_MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "inputs_catalog_availability_inquiries.sql"
AVAILABILITY_MIGRATION_NAME = "inputs_catalog_availability_inquiries_v3"


def apply_inputs_catalog_migration(engine: Engine) -> bool:
    if engine.dialect.name != "postgresql":
        return False
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-verified-inputs-v1"})
        conn.execute(text("CREATE TABLE IF NOT EXISTS drone_schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"))
        applied_any = False
        for name, path in ((MIGRATION_NAME, MIGRATION), (CROP_MIGRATION_NAME, CROP_MIGRATION),
                           (AVAILABILITY_MIGRATION_NAME, AVAILABILITY_MIGRATION)):
            already_applied = conn.execute(
                text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"), {"name": name}
            ).first()
            if already_applied:
                continue
            source = re.sub(r"(?m)^\s*--.*$", "", path.read_text(encoding="utf-8"))
            for statement in (part.strip() for part in source.split(";") if part.strip()):
                conn.exec_driver_sql(statement)
            conn.execute(
                text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                {"name": name},
            )
            applied_any = True
    return applied_any
