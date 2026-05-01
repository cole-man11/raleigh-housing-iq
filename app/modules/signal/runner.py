"""
Signal runner — Phase 2.

Loads the trained model bundle and evaluates all 3 signals against every
active listing that has computed features. Writes new signals to
signals.signals. Skips listings that already have a signal of the same type
created in the current pipeline run to avoid duplicates.
"""
import logging
import os
import pickle
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from db.connection import get_cursor
from settings import settings

logger = logging.getLogger(__name__)

MODELS_DIR = Path(os.getenv("MODELS_DIR", "/models"))
MODEL_PATH = MODELS_DIR / "price_model.pkl"


# ---------------------------------------------------------------------------
# Model loading
# ---------------------------------------------------------------------------

def load_model_bundle() -> dict | None:
    """Load model bundle from disk. Returns None if file doesn't exist."""
    if not MODEL_PATH.exists():
        logger.warning(
            "No model file found at %s — undervalued signal will be skipped. "
            "Run: docker compose exec app python scripts/train_model.py",
            MODEL_PATH,
        )
        return None
    with open(MODEL_PATH, "rb") as f:
        bundle = pickle.load(f)
    logger.info(
        "Model loaded (trained %s, %d rows, MAPE=%.1f%%)",
        bundle.get("trained_at", "unknown")[:10],
        bundle.get("training_rows", 0),
        bundle.get("mape") or 0,
    )
    return bundle


# ---------------------------------------------------------------------------
# Feature preparation (mirrors train_model.py)
# ---------------------------------------------------------------------------

def _prepare_features(row: dict, encoder, zip_median_sold_ppsf: float) -> list:
    """Build feature vector for a single active listing."""
    def safe_float(val, fallback=0.0):
        try:
            return float(val) if val is not None else fallback
        except (TypeError, ValueError):
            return fallback

    sqft = safe_float(row["sqft"], 1000)
    beds = safe_float(row["beds"], 3)
    baths = safe_float(row["baths"], 2)
    lot_sqft = safe_float(row["lot_sqft"], 0)
    year_built = safe_float(row["year_built"], 1990)
    zip_enc = encoder.transform([[str(row["zip_code"])]])[0][0]
    return [sqft, beds, baths, lot_sqft, year_built, zip_enc, zip_median_sold_ppsf]


# ---------------------------------------------------------------------------
# Data fetch
# ---------------------------------------------------------------------------

def _fetch_active_listings() -> list[dict]:
    """Fetch all active listings joined with their computed features."""
    import decimal

    def _native(v):
        """Convert Decimal → float, leave everything else as-is."""
        return float(v) if isinstance(v, decimal.Decimal) else v

    with get_cursor() as cur:
        cur.execute("""
            SELECT
                l.id,
                l.zip_code,
                l.price,
                l.sqft,
                l.beds,
                l.baths::FLOAT,
                l.lot_sqft,
                l.year_built,
                l.days_on_market,
                l.price_per_sqft::FLOAT,
                l.price_drop_count,
                l.last_price_drop_at,
                f.zip_median_price_per_sqft::FLOAT,
                f.zip_median_dom::FLOAT,
                f.price_vs_zip_pct::FLOAT,
                f.dom_vs_zip_pct::FLOAT,
                f.days_since_last_drop
            FROM processed.listings l
            JOIN features.listing_features f ON f.listing_id = l.id
            WHERE l.status = 'active'
              AND l.price IS NOT NULL
        """)
        cols = [d[0] for d in cur.description]
        return [
            {k: _native(v) for k, v in zip(cols, row)}
            for row in cur.fetchall()
        ]


def _fetch_zip_sold_medians() -> dict[str, float]:
    """
    Zip medians from sold comps (lagged view).
    Falls back to active listing medians if the sold view is empty —
    expected on fresh data where no comps are older than 30 days.
    """
    with get_cursor() as cur:
        cur.execute("SELECT zip_code, median_sold_ppsf FROM features.zip_aggregates_sold")
        sold = {row[0]: float(row[1]) for row in cur.fetchall() if row[1]}

    if sold:
        return sold

    logger.info("zip_aggregates_sold is empty (< 30 day lag) — falling back to active medians")
    with get_cursor() as cur:
        cur.execute("SELECT zip_code, median_price_per_sqft FROM features.zip_aggregates_active")
        return {row[0]: float(row[1]) for row in cur.fetchall() if row[1]}


def _fetch_price_history_first_price(listing_ids: list[str]) -> dict[str, int]:
    """Return the earliest recorded price for each listing with drop history."""
    if not listing_ids:
        return {}
    with get_cursor() as cur:
        cur.execute("""
            SELECT DISTINCT ON (listing_id)
                listing_id, price
            FROM raw.price_history
            WHERE listing_id = ANY(%s)
            ORDER BY listing_id, recorded_at ASC
        """, (listing_ids,))
        return {row[0]: row[1] for row in cur.fetchall()}


def _already_signalled(listing_id: str, signal_type: str) -> bool:
    """True if this listing already has an active signal of this type today."""
    with get_cursor() as cur:
        cur.execute("""
            SELECT 1 FROM signals.signals
            WHERE listing_id = %s
              AND signal_type = %s
              AND created_at >= NOW() - INTERVAL '1 hour'
            LIMIT 1
        """, (listing_id, signal_type))
        return cur.fetchone() is not None


def _write_signal(listing_id: str, signal_type: str,
                  score: float, metadata: dict) -> str:
    """Insert a signal row and return its UUID."""
    import json
    with get_cursor() as cur:
        cur.execute("""
            INSERT INTO signals.signals (listing_id, signal_type, score, metadata)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        """, (listing_id, signal_type, round(score, 3), json.dumps(metadata)))
        return str(cur.fetchone()[0])


# ---------------------------------------------------------------------------
# Signal 1: Undervalued (GBR model)
# ---------------------------------------------------------------------------

def _run_undervalued(listings: list[dict], bundle: dict,
                     zip_sold_medians: dict) -> int:
    model = bundle["model"]
    encoder = bundle["encoder"]
    threshold = settings.signal_score_threshold_undervalued
    fired = 0

    for row in listings:
        if _already_signalled(row["id"], "undervalued"):
            continue

        zip_median = zip_sold_medians.get(
            row["zip_code"],
            row.get("zip_median_price_per_sqft") or 250.0,
        )

        try:
            features = _prepare_features(row, encoder, zip_median)
            predicted = float(model.predict([features])[0])
        except Exception as e:
            logger.debug("Prediction failed for %s: %s", row["id"], e)
            continue

        if predicted <= 0 or row["price"] <= 0:
            continue

        score = (predicted - row["price"]) / predicted
        if score < threshold:
            continue

        low = round(score * 100 - 3, 1)
        high = round(score * 100 + 3, 1)
        _write_signal(row["id"], "undervalued", score, {
            "predicted_price": int(predicted),
            "list_price": row["price"],
            "score": round(score, 4),
            "headline": f"Likely undervalued by {max(0,low):.0f}–{high:.0f}%",
            "recommendation": "Schedule a showing — comparable sales suggest room before price corrects",
            "zip_median_sold_ppsf": round(zip_median, 2),
            "price_per_sqft": float(row["price_per_sqft"] or 0),
        })
        fired += 1
        logger.debug("undervalued: %s  score=%.3f  predicted=$%d  ask=$%d",
                     row["id"], score, int(predicted), row["price"])

    return fired


# ---------------------------------------------------------------------------
# Signal 2: Price Drop Momentum (rule-based)
# ---------------------------------------------------------------------------

def _run_price_drop_momentum(listings: list[dict]) -> int:
    candidates = [r for r in listings if (r["price_drop_count"] or 0) >= 2]
    if not candidates:
        return 0

    first_prices = _fetch_price_history_first_price(
        [r["id"] for r in candidates]
    )
    fired = 0

    for row in candidates:
        if _already_signalled(row["id"], "price_drop_momentum"):
            continue

        days_since = row.get("days_since_last_drop")
        if days_since is None or days_since > 30:
            continue

        original_price = first_prices.get(row["id"])
        if not original_price or original_price <= 0:
            continue

        total_drop_pct = (original_price - row["price"]) / original_price
        if total_drop_pct < 0.03:
            continue

        drop_count = row["price_drop_count"]
        score = min(drop_count / 5.0, 1.0)

        _write_signal(row["id"], "price_drop_momentum", score, {
            "price_drop_count": drop_count,
            "days_since_last_drop": days_since,
            "original_price": original_price,
            "current_price": row["price"],
            "total_drop_pct": round(total_drop_pct * 100, 1),
            "headline": f"{drop_count} price drops in {days_since} days — seller showing urgency",
            "recommendation": "Strong negotiating position — consider offering below current ask",
        })
        fired += 1
        logger.debug("price_drop_momentum: %s  drops=%d  drop_pct=%.1f%%",
                     row["id"], drop_count, total_drop_pct * 100)

    return fired


# ---------------------------------------------------------------------------
# Signal 3: Stale Listing (rule-based)
# ---------------------------------------------------------------------------

def _run_stale_listing(listings: list[dict]) -> int:
    multiplier = settings.signal_score_threshold_stale_dom_multiplier
    fired = 0

    for row in listings:
        dom = row.get("days_on_market")
        zip_median_dom = row.get("zip_median_dom")

        if dom is None or zip_median_dom is None or zip_median_dom <= 0:
            continue

        if dom <= zip_median_dom * multiplier:
            continue

        if _already_signalled(row["id"], "stale_listing"):
            continue

        score = min((dom - zip_median_dom) / zip_median_dom, 1.0)
        _write_signal(row["id"], "stale_listing", score, {
            "days_on_market": dom,
            "zip_median_dom": round(zip_median_dom, 1),
            "dom_vs_zip_pct": round((dom / zip_median_dom - 1) * 100, 1),
            "headline": f"{dom} days on market vs. {zip_median_dom:.0f} median for {row['zip_code']} — leverage opportunity",
            "recommendation": "Seller likely motivated — test with an offer at or below ask",
        })
        fired += 1
        logger.debug("stale_listing: %s  dom=%d  zip_median=%.0f",
                     row["id"], dom, zip_median_dom)

    return fired


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_signals(model_bundle: dict | None = None) -> int:
    """
    Run all 3 signals against active listings with features.
    Returns total new signals written.
    """
    listings = _fetch_active_listings()
    if not listings:
        logger.info("No active listings with features — skipping signals")
        return 0

    zip_sold_medians = _fetch_zip_sold_medians()
    total = 0

    # Signal 1: Undervalued — requires model AND MAPE within quality gate
    MAPE_GATE = 15.0
    mape = model_bundle.get("mape") if model_bundle else None

    if not model_bundle:
        logger.info("Signal undervalued: skipped (no model)")
    elif mape is None or mape > MAPE_GATE:
        logger.info(
            "Signal undervalued: suppressed (MAPE=%.1f%% exceeds %.0f%% gate — "
            "load more sold comps and retrain to activate)",
            mape or 0, MAPE_GATE,
        )
    else:
        n = _run_undervalued(listings, model_bundle, zip_sold_medians)
        logger.info("Signal undervalued: %d fired", n)
        total += n

    # Signal 2: Price drop momentum
    n = _run_price_drop_momentum(listings)
    logger.info("Signal price_drop_momentum: %d fired", n)
    total += n

    # Signal 3: Stale listing
    n = _run_stale_listing(listings)
    logger.info("Signal stale_listing: %d fired", n)
    total += n

    logger.info("Signals total: %d new", total)
    return total
