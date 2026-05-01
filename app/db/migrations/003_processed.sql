CREATE TABLE IF NOT EXISTS processed.listings (
    id                  TEXT PRIMARY KEY,
    address             TEXT,
    city                TEXT,
    zip_code            TEXT,
    price               INTEGER,
    sqft                INTEGER,
    beds                SMALLINT,
    baths               NUMERIC(3,1),
    lot_sqft            INTEGER,
    year_built          SMALLINT,
    price_per_sqft      NUMERIC(10,2),
    days_on_market      INTEGER,
    status              TEXT,           -- 'active' | 'pending' | 'sold'
    sold_price          INTEGER,        -- sold listings only (model training)
    sold_date           DATE,
    property_type       TEXT,
    lat                 NUMERIC(9,6),
    lon                 NUMERIC(9,6),
    price_drop_count    SMALLINT DEFAULT 0,
    last_price_drop_at  TIMESTAMPTZ,
    source              TEXT,
    processed_at        TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_processed_listings_zip_status
    ON processed.listings(zip_code, status);

CREATE INDEX IF NOT EXISTS idx_processed_listings_status
    ON processed.listings(status);

CREATE INDEX IF NOT EXISTS idx_processed_listings_updated_at
    ON processed.listings(updated_at DESC);
