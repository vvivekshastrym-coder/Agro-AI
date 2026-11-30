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


def apply_data_sources_migration(engine: Engine) -> bool:
    """Ensure runtime tables used by weather, mandi and data-source telemetry exist."""
    if engine.dialect.name != "postgresql":
        return False

    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-data-sources-v1"})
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
    return True
