ALTER TABLE marketplace_sellers
    ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE marketplace_products
    ADD COLUMN IF NOT EXISTS image_url VARCHAR(1000);
ALTER TABLE marketplace_products
    ADD COLUMN IF NOT EXISTS availability_verified_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS ix_marketplace_products_available_recent
    ON marketplace_products (in_stock, availability_verified_at);

CREATE TABLE IF NOT EXISTS marketplace_inquiries (
    id VARCHAR PRIMARY KEY,
    user_id VARCHAR NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    product_id VARCHAR NOT NULL REFERENCES marketplace_products(id) ON DELETE CASCADE,
    seller_id VARCHAR NOT NULL REFERENCES marketplace_sellers(id) ON DELETE CASCADE,
    message TEXT NOT NULL,
    status VARCHAR(24) NOT NULL DEFAULT 'new',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_marketplace_inquiries_user_id ON marketplace_inquiries (user_id);
CREATE INDEX IF NOT EXISTS ix_marketplace_inquiries_product_id ON marketplace_inquiries (product_id);
CREATE INDEX IF NOT EXISTS ix_marketplace_inquiries_seller_id ON marketplace_inquiries (seller_id);
CREATE INDEX IF NOT EXISTS ix_marketplace_inquiries_status ON marketplace_inquiries (status);
CREATE INDEX IF NOT EXISTS ix_marketplace_inquiries_created_at ON marketplace_inquiries (created_at);
