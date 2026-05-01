-- SERVING view: active listings, used by stale_listing signal + listing_features
CREATE MATERIALIZED VIEW IF NOT EXISTS features.zip_aggregates_active AS
SELECT
    zip_code,
    COUNT(*)                                                          AS listing_count,
    AVG(price_per_sqft)                                              AS avg_price_per_sqft,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY price_per_sqft)     AS median_price_per_sqft,
    STDDEV(price_per_sqft)                                           AS stddev_price_per_sqft,
    AVG(days_on_market)                                              AS avg_dom,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days_on_market)     AS median_dom
FROM processed.listings
WHERE status = 'active'
  AND price_per_sqft IS NOT NULL
  AND days_on_market IS NOT NULL
GROUP BY zip_code;

CREATE UNIQUE INDEX IF NOT EXISTS idx_zip_aggregates_active_zip
    ON features.zip_aggregates_active(zip_code);

-- TRAINING view: sold comps only, lagged 30 days — used in model training notebook
-- Prevents training leakage: zip features can't include the listing being predicted
CREATE MATERIALIZED VIEW IF NOT EXISTS features.zip_aggregates_sold AS
SELECT
    zip_code,
    COUNT(*)                                                          AS sold_count,
    AVG(sold_price::NUMERIC / NULLIF(sqft, 0))                      AS avg_sold_ppsf,
    PERCENTILE_CONT(0.5) WITHIN GROUP
        (ORDER BY sold_price::NUMERIC / NULLIF(sqft, 0))            AS median_sold_ppsf,
    STDDEV(sold_price::NUMERIC / NULLIF(sqft, 0))                   AS stddev_sold_ppsf
FROM processed.listings
WHERE status = 'sold'
  AND sold_price IS NOT NULL
  AND sqft > 0
  AND updated_at < NOW() - INTERVAL '30 days'
GROUP BY zip_code;

CREATE UNIQUE INDEX IF NOT EXISTS idx_zip_aggregates_sold_zip
    ON features.zip_aggregates_sold(zip_code);

-- Per-listing features for signal computation
CREATE TABLE IF NOT EXISTS features.listing_features (
    listing_id                  TEXT PRIMARY KEY,
    price_per_sqft              NUMERIC(10,2),
    zip_avg_price_per_sqft      NUMERIC(10,2),
    zip_median_price_per_sqft   NUMERIC(10,2),
    zip_avg_dom                 NUMERIC(10,2),
    zip_median_dom              NUMERIC(10,2),
    price_vs_zip_pct            NUMERIC(6,3),   -- (ppsf - zip_avg) / zip_avg
    dom_vs_zip_pct              NUMERIC(6,3),   -- (dom - zip_median) / zip_median
    price_drop_count            SMALLINT,
    days_since_last_drop        INTEGER,
    computed_at                 TIMESTAMPTZ DEFAULT NOW()
);
