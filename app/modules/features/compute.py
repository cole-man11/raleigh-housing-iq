"""
Features module — refreshes materialized views, computes features.listing_features
for all active listings. Must run after ETL.
"""
import logging
from datetime import datetime, timezone

from db.connection import autocommit_cursor, get_cursor

logger = logging.getLogger(__name__)


def refresh_zip_aggregates() -> None:
    """Refresh both materialized views. Must run outside a transaction block."""
    with autocommit_cursor() as cur:
        cur.execute("REFRESH MATERIALIZED VIEW features.zip_aggregates_active")
        cur.execute("REFRESH MATERIALIZED VIEW features.zip_aggregates_sold")
    logger.info("Materialized views refreshed")


def compute_listing_features() -> int:
    """
    Compute features.listing_features for all active listings that have a matching
    zip aggregate. Returns count of features upserted.
    """
    now = datetime.now(timezone.utc)

    with get_cursor() as cur:
        cur.execute(
            """
            INSERT INTO features.listing_features (
                listing_id,
                price_per_sqft,
                zip_avg_price_per_sqft,
                zip_median_price_per_sqft,
                zip_avg_dom,
                zip_median_dom,
                price_vs_zip_pct,
                dom_vs_zip_pct,
                price_drop_count,
                days_since_last_drop,
                computed_at
            )
            SELECT
                l.id,
                l.price_per_sqft,
                z.avg_price_per_sqft,
                z.median_price_per_sqft,
                z.avg_dom,
                z.median_dom,
                CASE
                    WHEN z.avg_price_per_sqft > 0
                    THEN ROUND(((l.price_per_sqft - z.avg_price_per_sqft) / z.avg_price_per_sqft)::NUMERIC, 3)
                    ELSE NULL
                END,
                CASE
                    WHEN z.median_dom > 0
                    THEN ROUND(((l.days_on_market::NUMERIC - z.median_dom) / z.median_dom)::NUMERIC, 3)
                    ELSE NULL
                END,
                l.price_drop_count,
                CASE
                    WHEN l.last_price_drop_at IS NOT NULL
                    THEN EXTRACT(DAY FROM (%s - l.last_price_drop_at))::INTEGER
                    ELSE NULL
                END,
                %s
            FROM processed.listings l
            JOIN features.zip_aggregates_active z ON z.zip_code = l.zip_code
            WHERE l.status = 'active'
              AND l.price_per_sqft IS NOT NULL
            ON CONFLICT (listing_id) DO UPDATE SET
                price_per_sqft              = EXCLUDED.price_per_sqft,
                zip_avg_price_per_sqft      = EXCLUDED.zip_avg_price_per_sqft,
                zip_median_price_per_sqft   = EXCLUDED.zip_median_price_per_sqft,
                zip_avg_dom                 = EXCLUDED.zip_avg_dom,
                zip_median_dom              = EXCLUDED.zip_median_dom,
                price_vs_zip_pct            = EXCLUDED.price_vs_zip_pct,
                dom_vs_zip_pct              = EXCLUDED.dom_vs_zip_pct,
                price_drop_count            = EXCLUDED.price_drop_count,
                days_since_last_drop        = EXCLUDED.days_since_last_drop,
                computed_at                 = EXCLUDED.computed_at
            """,
            (now, now),
        )
        count = cur.rowcount

    logger.info("Computed features for %d active listings", count)
    return count


def run() -> int:
    """Full feature refresh: mat views + listing features. Returns feature count."""
    refresh_zip_aggregates()
    return compute_listing_features()
