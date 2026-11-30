-- ==============================================================================
-- Migration: Contact Submissions & Leadership Inquiries
-- Table: contact_submissions
-- ==============================================================================

CREATE TABLE IF NOT EXISTS contact_submissions (
    id VARCHAR PRIMARY KEY,
    submission_reference VARCHAR(32) NOT NULL UNIQUE,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(255) NOT NULL,
    phone VARCHAR(30),
    organization VARCHAR(150),
    enquiry_category VARCHAR(50) NOT NULL,
    subject VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    privacy_consent BOOLEAN NOT NULL DEFAULT TRUE,
    status VARCHAR(30) NOT NULL DEFAULT 'new',
    priority VARCHAR(20) NOT NULL DEFAULT 'medium',
    assigned_admin_id VARCHAR REFERENCES admin_users(id) ON DELETE SET NULL,
    internal_notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    response_history JSONB NOT NULL DEFAULT '[]'::jsonb,
    email_notification_sent BOOLEAN NOT NULL DEFAULT FALSE,
    email_delivery_status VARCHAR(50) NOT NULL DEFAULT 'pending',
    source VARCHAR(50) NOT NULL DEFAULT 'web_contact_page',
    client_ip VARCHAR(50),
    user_agent VARCHAR(255),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE
);

CREATE INDEX IF NOT EXISTS idx_contact_submissions_ref ON contact_submissions(submission_reference);
CREATE INDEX IF NOT EXISTS idx_contact_submissions_email ON contact_submissions(email);
CREATE INDEX IF NOT EXISTS idx_contact_submissions_category ON contact_submissions(enquiry_category);
CREATE INDEX IF NOT EXISTS idx_contact_submissions_status ON contact_submissions(status);
CREATE INDEX IF NOT EXISTS idx_contact_submissions_created_at ON contact_submissions(created_at DESC);
