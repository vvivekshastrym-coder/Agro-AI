-- Free-tier successful-diagnosis quota, idempotency ledger, and plan configuration.
CREATE TABLE IF NOT EXISTS diagnosis_quota_config (
    plan_key VARCHAR(30) PRIMARY KEY,
    daily_limit INTEGER NOT NULL CHECK (daily_limit BETWEEN 1 AND 1000),
    updated_by VARCHAR REFERENCES users(id) ON DELETE SET NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
INSERT INTO diagnosis_quota_config (plan_key, daily_limit) VALUES ('free', 10)
ON CONFLICT (plan_key) DO NOTHING;

CREATE TABLE IF NOT EXISTS diagnosis_quota_daily (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ist_date VARCHAR(10) NOT NULL,
    successful_count INTEGER NOT NULL DEFAULT 0 CHECK (successful_count >= 0),
    reserved_count INTEGER NOT NULL DEFAULT 0 CHECK (reserved_count >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_diagnosis_quota_user_day UNIQUE (user_id, ist_date)
);
CREATE INDEX IF NOT EXISTS ix_diagnosis_quota_daily_user_id ON diagnosis_quota_daily(user_id);
CREATE INDEX IF NOT EXISTS ix_diagnosis_quota_daily_ist_date ON diagnosis_quota_daily(ist_date);

CREATE TABLE IF NOT EXISTS diagnosis_request_logs (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    request_id VARCHAR(128) NOT NULL,
    request_hash VARCHAR(64) NOT NULL,
    ist_date VARCHAR(10) NOT NULL,
    state VARCHAR(24) NOT NULL DEFAULT 'processing',
    report_id VARCHAR REFERENCES diagnosis_reports(id) ON DELETE SET NULL,
    error_category VARCHAR(80),
    provider VARCHAR(80),
    processing_ms INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    CONSTRAINT uq_diagnosis_request_user_key UNIQUE (user_id, request_id)
);
CREATE INDEX IF NOT EXISTS ix_diagnosis_request_logs_user_id ON diagnosis_request_logs(user_id);
CREATE INDEX IF NOT EXISTS ix_diagnosis_request_logs_ist_date ON diagnosis_request_logs(ist_date);
CREATE INDEX IF NOT EXISTS ix_diagnosis_request_logs_state ON diagnosis_request_logs(state);
CREATE INDEX IF NOT EXISTS ix_diagnosis_request_logs_created_at ON diagnosis_request_logs(created_at);

ALTER TABLE diagnosis_quota_config ENABLE ROW LEVEL SECURITY;
ALTER TABLE diagnosis_quota_daily ENABLE ROW LEVEL SECURITY;
ALTER TABLE diagnosis_request_logs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON diagnosis_quota_config, diagnosis_quota_daily, diagnosis_request_logs FROM anon, authenticated;
