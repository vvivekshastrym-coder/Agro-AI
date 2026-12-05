"""Install the diagnosis quota tables on managed PostgreSQL deployments."""
from pathlib import Path
import re

from sqlalchemy import Engine, text

MIGRATION = Path(__file__).resolve().parents[2] / "migrations" / "diagnosis_free_quota.sql"
DIAGNOSIS_QUOTA_MIGRATION_NAME = "diagnosis_free_quota_v1"
DIAGNOSIS_TELEMETRY_MIGRATION_NAME = "diagnosis_request_logs_telemetry_v2"


def _statements(source: str) -> list[str]:
    source = re.sub(r"(?m)^\s*--.*$", "", source)
    return [part.strip() for part in source.split(";") if part.strip()]


def apply_diagnosis_quota_migration(engine: Engine) -> bool:
    """Apply idempotent DDL at startup under a transaction-scoped lock."""
    if engine.dialect.name != "postgresql":
        return False
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-diagnosis-free-quota-v1"})
        conn.execute(text("CREATE TABLE IF NOT EXISTS drone_schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"))
        already_applied = conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"),
            {"name": DIAGNOSIS_QUOTA_MIGRATION_NAME},
        ).first()
        if not already_applied:
            for statement in _statements(MIGRATION.read_text(encoding="utf-8")):
                conn.exec_driver_sql(statement)
            conn.execute(
                text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                {"name": DIAGNOSIS_QUOTA_MIGRATION_NAME},
            )

        already_telemetry = conn.execute(
            text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"),
            {"name": DIAGNOSIS_TELEMETRY_MIGRATION_NAME},
        ).first()
        if not already_telemetry:
            # Idempotently add telemetry, stage and state columns to diagnosis_request_logs
            alter_statements = [
                "ALTER TABLE diagnosis_request_logs ADD COLUMN IF NOT EXISTS progress_stage VARCHAR(50) DEFAULT 'queued'",
                "ALTER TABLE diagnosis_request_logs ADD COLUMN IF NOT EXISTS error_message TEXT",
                "ALTER TABLE diagnosis_request_logs ADD COLUMN IF NOT EXISTS result_payload JSON",
                "ALTER TABLE diagnosis_request_logs ADD COLUMN IF NOT EXISTS retry_count INTEGER DEFAULT 0",
                "ALTER TABLE diagnosis_request_logs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ DEFAULT NOW()",
            ]
            for alt in alter_statements:
                try:
                    conn.exec_driver_sql(alt)
                except Exception:
                    pass
            conn.execute(
                text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
                {"name": DIAGNOSIS_TELEMETRY_MIGRATION_NAME},
            )
    return True
