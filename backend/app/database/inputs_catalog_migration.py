"""Apply the additive verified-inputs catalog migration on managed PostgreSQL."""
from pathlib import Path
import re

from sqlalchemy import Engine, text

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "verified_inputs_catalog.sql"
MIGRATION_NAME = "verified_inputs_catalog_v1"


def apply_inputs_catalog_migration(engine: Engine) -> bool:
    if engine.dialect.name != "postgresql":
        return False
    source = re.sub(r"(?m)^\s*--.*$", "", MIGRATION.read_text(encoding="utf-8"))
    statements = [part.strip() for part in source.split(";") if part.strip()]
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-verified-inputs-v1"})
        conn.execute(text("CREATE TABLE IF NOT EXISTS drone_schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"))
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"), {"name": MIGRATION_NAME}).first():
            return False
        for statement in statements:
            conn.exec_driver_sql(statement)
        conn.execute(text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"), {"name": MIGRATION_NAME})
    return True
