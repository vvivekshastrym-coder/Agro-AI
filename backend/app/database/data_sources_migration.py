"""Create the shared external data source registry tables on managed PostgreSQL."""
from sqlalchemy import Engine, text
from .models import (
    DataSourceRegistry,
    DataSyncLog,
    DatasetRegistry,
    EvidenceVerificationLog,
    ExternalApiCallLog,
    KnowledgeChunk,
    KnowledgeSource,
)


MIGRATION_NAME = "data_sources_registry_v1"


def apply_data_sources_migration(engine: Engine) -> bool:
    """Ensure runtime tables used by weather, mandi and data-source telemetry exist."""
    if engine.dialect.name != "postgresql":
        return False

    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-data-sources-v1"})
        conn.execute(text("CREATE TABLE IF NOT EXISTS drone_schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"))
        if conn.execute(text("SELECT 1 FROM drone_schema_migrations WHERE name = :name"), {"name": MIGRATION_NAME}).first():
            return False
        # Create just the runtime tables needed by Agro GPT's live-data and RAG
        # paths. Vercel skips the full metadata scan at startup, so these need an
        # explicit, additive migration when a production database is incomplete.
        for model in (
            DataSourceRegistry,
            DataSyncLog,
            KnowledgeSource,
            DatasetRegistry,
            KnowledgeChunk,
            ExternalApiCallLog,
            EvidenceVerificationLog,
        ):
            model.__table__.create(bind=conn, checkfirst=True)
        conn.execute(
            text("INSERT INTO drone_schema_migrations (name) VALUES (:name) ON CONFLICT (name) DO NOTHING"),
            {"name": MIGRATION_NAME},
        )
    return True
