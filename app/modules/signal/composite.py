"""
Composite signal runner — Phase 5 (schema_version=2).

Replaces three independent signal writers with one composite opportunity score
per listing per pipeline run. Combines:
  - Value dimension:   undervalued_score (MAPE-weighted — fades when model unreliable)
  - Urgency dimension: max(stale_score, momentum_score * 1.2)

Produces one signal row and one alert type per listing.
Old v1 signals are soft-deprecated via deprecated_at, not deleted.
"""
import json
import logging
from datetime import datetime, timezone

from db.connection import get_cursor
from modules.signal.runner import (
    _fetch_active_listings,
    _fetch_zip_sold_medians,
    _fetch_price_history_first_price,
    _prepare_features,
)
from settings import settings

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2
MIN_OPPORTUNITY_SCORE = 0.08   # composite must exceed this to generate an alert


# ---------------------------------------------------------------------------
# Sub-score computation
# ---------------------------------------------------------------------------

def _undervalued_score(row: dict, bundle: dict, zip_sold_medians: dict) -> float:
    """Returns 0.0 if model is absent, unreliable, or gap below threshold."""
    if not bundle:
        return 0.0

    mape = bundle.get("mape") or 999
    value_weight = max(0.0, 1.0 - (mape / 15.0))
    if value_weight == 0.0:
        return 0.0

    encoder = bundle["encoder"]
    zip_median = zip_sold_medians.get(
        row["zip_code"],
        row.get("zip_median_price_per_sqft") or 250.0,
    )

    try:
        features = _prepare_features(row, encoder, zip_median)
        predicted = float(bundle["model"].predict([features])[0])
    except Exception:
        return 0.0

    if predicted <= 0 or row["price"] <= 0:
        return 0.0

    raw_score = (predicted - row["price"]) / predicted
    return max(0.0, min(raw_score * value_weight, 0.30))


def _stale_score(row: dict) -> float:
    dom = row.get("days_on_market")
    zip_median_dom = row.get("zip_median_dom")
    multiplier = settings.signal_score_threshold_stale_dom_multiplier

    if not dom or not zip_median_dom or zip_median_dom <= 0:
        return 0.0
    if dom <= zip_median_dom * multiplier:
        return 0.0

    return min((dom - zip_median_dom) / zip_median_dom, 1.0)


def _momentum_score(row: dict, first_prices: dict) -> float:
    drop_count = row.get("price_drop_count") or 0
    days_since = row.get("days_since_last_drop")

    if drop_count < 2 or days_since is None or days_since > 30:
        return 0.0

    original = first_prices.get(row["id"])
    if not original or original <= 0:
        return 0.0

    total_drop = (original - row["price"]) / original
    if total_drop < 0.03:
        return 0.0

    return min(drop_count / 5.0, 1.0)


# ---------------------------------------------------------------------------
# Alert type derivation
# ---------------------------------------------------------------------------

def _derive_alert_type(value_score: float, stale: float, momentum: float) -> str:
    has_value   = value_score > 0.07
    has_urgency = max(stale, momentum) > 0.10

    if has_value and has_urgency:
        return "undervalued_motivated"
    if has_value:
        return "undervalued"
    if momentum >= stale:
        return "price_drop_momentum"
    return "stale_listing"


def _build_metadata(alert_type: str, value_score: float, stale: float,
                    momentum: float, opportunity_score: float,
                    row: dict, bundle: dict | None,
                    zip_sold_medians: dict) -> dict:
    meta: dict = {
        "alert_type":        alert_type,
        "opportunity_score": round(opportunity_score, 4),
        "value_score":       round(value_score, 4),
        "urgency_score":     round(max(stale, momentum * 1.2), 4),
        "stale_score":       round(stale, 4),
        "momentum_score":    round(momentum, 4),
    }

    if alert_type in ("undervalued", "undervalued_motivated") and bundle:
        zip_median = zip_sold_medians.get(
            row["zip_code"],
            row.get("zip_median_price_per_sqft") or 250.0,
        )
        try:
            features = _prepare_features(row, bundle["encoder"], zip_median)
            predicted = float(bundle["model"].predict([features])[0])
            pct_low  = round(value_score * 100 - 3, 1)
            pct_high = round(value_score * 100 + 3, 1)
            meta["predicted_price"] = int(predicted)
            meta["headline"] = f"Likely undervalued by {max(0,pct_low):.0f}–{pct_high:.0f}%"
            if alert_type == "undervalued_motivated":
                meta["recommendation"] = (
                    "Undervalued listing with motivated seller — strong buy signal"
                )
            else:
                meta["recommendation"] = (
                    "Schedule a showing — comparable sales suggest room before price corrects"
                )
        except Exception:
            pass

    if alert_type == "price_drop_momentum":
        meta["headline"] = (
            f"{row.get('price_drop_count')} price drops in "
            f"{row.get('days_since_last_drop')} days — seller showing urgency"
        )
        meta["recommendation"] = (
            "Strong negotiating position — consider offering below current ask"
        )

    if alert_type in ("stale_listing", "undervalued_motivated"):
        dom = row.get("days_on_market")
        zip_med = row.get("zip_median_dom")
        if dom and zip_med:
            if alert_type == "stale_listing":
                meta["headline"] = (
                    f"{dom} days on market vs. {zip_med:.0f} median "
                    f"for {row['zip_code']} — leverage opportunity"
                )
                meta["recommendation"] = (
                    "Seller likely motivated — test with an offer at or below ask"
                )

    return meta


# ---------------------------------------------------------------------------
# Dedup check
# ---------------------------------------------------------------------------

def _already_composite_signalled(listing_id: str) -> bool:
    with get_cursor() as cur:
        cur.execute("""
            SELECT 1 FROM signals.signals
            WHERE listing_id = %s
              AND schema_version = 2
              AND created_at >= NOW() - INTERVAL '1 hour'
            LIMIT 1
        """, (listing_id,))
        return cur.fetchone() is not None


def _write_composite_signal(listing_id: str, alert_type: str,
                             score: float, metadata: dict) -> str:
    with get_cursor() as cur:
        cur.execute("""
            INSERT INTO signals.signals
                (listing_id, signal_type, score, metadata, schema_version)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
        """, (listing_id, alert_type, round(score, 4),
              json.dumps(metadata), SCHEMA_VERSION))
        return str(cur.fetchone()[0])


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_composite_signals(model_bundle: dict | None = None) -> int:
    """
    Compute one composite opportunity score per active listing.
    Writes schema_version=2 signal rows. Returns count fired.
    """
    listings = _fetch_active_listings()
    if not listings:
        logger.info("No active listings with features — skipping composite signals")
        return 0

    zip_sold_medians = _fetch_zip_sold_medians()

    # Fetch first prices for momentum signal (only for listings with drops)
    drop_candidates = [r["id"] for r in listings if (r.get("price_drop_count") or 0) >= 2]
    first_prices = _fetch_price_history_first_price(drop_candidates)

    mape = model_bundle.get("mape") if model_bundle else None
    value_weight = max(0.0, 1.0 - (mape / 15.0)) if mape else 0.0
    logger.info(
        "Composite signals — model MAPE=%.1f%% value_weight=%.2f listings=%d",
        mape or 0, value_weight, len(listings),
    )

    fired = 0
    for row in listings:
        if _already_composite_signalled(row["id"]):
            continue

        v_score  = _undervalued_score(row, model_bundle, zip_sold_medians)
        s_score  = _stale_score(row)
        m_score  = _momentum_score(row, first_prices)

        urgency  = max(s_score, m_score * 1.2)
        opp      = (0.45 * v_score) + (0.55 * urgency)

        if opp < MIN_OPPORTUNITY_SCORE:
            continue

        alert_type = _derive_alert_type(v_score, s_score, m_score)
        metadata   = _build_metadata(
            alert_type, v_score, s_score, m_score, opp,
            row, model_bundle, zip_sold_medians,
        )

        _write_composite_signal(row["id"], alert_type, opp, metadata)
        fired += 1
        logger.debug("composite: %s  type=%s  score=%.3f", row["id"], alert_type, opp)

    logger.info("Composite signals fired: %d", fired)
    return fired
