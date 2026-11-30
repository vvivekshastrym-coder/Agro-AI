-- Add suitable crop metadata for catalog search after the verified-inputs v1 migration.
ALTER TABLE marketplace_products ADD COLUMN IF NOT EXISTS suitable_crops JSONB;
