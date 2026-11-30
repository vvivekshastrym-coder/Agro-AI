"""Create the shared external data source registry tables on managed PostgreSQL."""
from sqlalchemy import Engine, text


def apply_data_sources_migration(engine: Engine) -> bool:
    """Ensure runtime tables used by weather, mandi and data-source telemetry exist."""
    if engine.dialect.name != "postgresql":
        return False

    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": "agro-ai-data-sources-v1"})
        conn.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS data_sources (
                key VARCHAR(60) PRIMARY KEY,
                provider_name VARCHAR(150) NOT NULL,
                provider_type VARCHAR(50) NOT NULL,
                department_slug VARCHAR(50) NOT NULL,
                endpoint_reference VARCHAR(300),
                supported_modules JSONB NOT NULL DEFAULT '[]'::jsonb,
                priority INTEGER NOT NULL DEFAULT 1,
                freshness_threshold_hours INTEGER NOT NULL DEFAULT 24,
                is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                last_retrieved_at TIMESTAMPTZ,
                last_source_reporting_date VARCHAR(40),
                last_status VARCHAR(30) NOT NULL DEFAULT 'unverified',
                last_error TEXT,
                updated_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.exec_driver_sql("""
            CREATE TABLE IF NOT EXISTS data_sync_logs (
                id TEXT PRIMARY KEY,
                source_key VARCHAR(60) NOT NULL REFERENCES data_sources(key) ON DELETE CASCADE,
                triggered_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                status VARCHAR(30) NOT NULL,
                records_fetched INTEGER NOT NULL DEFAULT 0,
                records_saved INTEGER NOT NULL DEFAULT 0,
                source_reporting_date VARCHAR(40),
                error_message TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_data_sync_logs_source_key ON data_sync_logs (source_key)"
        )
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_data_sync_logs_created_at ON data_sync_logs (created_at)"
        )
    return True
