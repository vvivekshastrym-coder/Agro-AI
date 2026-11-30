"""Install the diagnosis quota tables on managed PostgreSQL deployments."""
from pathlib import Path
import re

from sqlalchemy import Engine, text

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "diagnosis_free_quota.sql"


def _statements(source: str) -> list[str]:
    source = re.sub(r"(?m)^\s*--.*$", "", source)
    return [part.strip() for part in source.split(";") if part.strip()]


def apply_diagnosis_quota_migration(engine: Engine) -> bool:
    """Apply idempotent DDL at startup under a transaction-scoped lock."""
    if engine.dialect.name != "postgresql":
        return False
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-diagnosis-free-quota-v1"})
        already_applied = conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"),
            {"name": "diagnosis_free_quota_v1"},
        ).first()
        if already_applied:
            return False
        for statement in _statements(MIGRATION.read_text(encoding="utf-8")):
            conn.exec_driver_sql(statement)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": "diagnosis_free_quota_v1"},
        )
    return True
