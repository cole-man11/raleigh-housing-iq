"""
Alert generator — Phase 3.

Reads signals that don't yet have an alert, generates a structured alert
(headline + recommendation from signal metadata, explanation from Claude),
and writes to signals.alerts.

Claude explanation is skipped gracefully if ANTHROPIC_API_KEY is not set —
alerts are still created with headline and recommendation only.
"""
import json
import logging
import os

from db.connection import get_cursor

logger = logging.getLogger(__name__)

_anthropic_client = None


def _get_client():
    global _anthropic_client
    if _anthropic_client is not None:
        return _anthropic_client
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not api_key or api_key.startswith("sk-ant-..."):
        return None
    try:
        import anthropic
        _anthropic_client = anthropic.Anthropic(api_key=api_key)
        logger.info("Anthropic client initialised")
    except Exception as e:
        logger.warning("Could not initialise Anthropic client: %s", e)
    return _anthropic_client


SYSTEM_PROMPT = """You write brief, factual explanations for real estate alerts.
Output exactly 2-3 sentences. Be specific and use the numbers provided.
Do not give financial advice. Do not invent facts not in the input."""


def _build_prompt(signal_type: str, metadata: dict, listing: dict) -> str:
    price = listing.get("price", 0)
    zip_code = listing.get("zip_code", "")
    ppsf = listing.get("price_per_sqft") or 0
    beds = listing.get("beds") or ""
    baths = listing.get("baths") or ""
    sqft = listing.get("sqft") or ""

    if signal_type == "undervalued":
        return (
            f"Signal: undervalued listing\n"
            f"List price: ${price:,}\n"
            f"Model fair value estimate: ${metadata.get('predicted_price', 0):,}\n"
            f"Discount vs fair value: {metadata.get('score', 0)*100:.1f}%\n"
            f"ZIP {zip_code} median sold $/sqft: ${metadata.get('zip_median_sold_ppsf', 0):.0f}\n"
            f"This listing: ${ppsf:.0f}/sqft\n"
            f"Beds/baths/sqft: {beds}bd/{baths}ba/{sqft:,}sqft\n"
            f"Explain in 2-3 sentences why this listing warrants attention."
        )
    if signal_type == "price_drop_momentum":
        return (
            f"Signal: price drop momentum\n"
            f"Current price: ${price:,}\n"
            f"Price drops: {metadata.get('price_drop_count')} drops "
            f"over {metadata.get('days_since_last_drop')} days\n"
            f"Total reduction: {metadata.get('total_drop_pct', 0):.1f}% from original ask\n"
            f"ZIP {zip_code} median DOM: {listing.get('days_on_market', '')} days\n"
            f"Explain in 2-3 sentences what this pattern suggests about seller motivation."
        )
    if signal_type == "stale_listing":
        return (
            f"Signal: stale listing\n"
            f"Days on market: {listing.get('days_on_market')}\n"
            f"ZIP {zip_code} median DOM: {metadata.get('zip_median_dom', 0):.0f}\n"
            f"DOM vs median: +{metadata.get('dom_vs_zip_pct', 0):.0f}%\n"
            f"List price: ${price:,} at ${ppsf:.0f}/sqft\n"
            f"Explain in 2-3 sentences what this suggests about negotiating position."
        )
    return f"Signal: {signal_type}. Listing at ${price:,} in {zip_code}. Explain briefly."


def _call_claude(signal_type: str, metadata: dict, listing: dict) -> str | None:
    client = _get_client()
    if not client:
        return None
    try:
        import anthropic
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=150,
            system=[{
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }],
            messages=[{
                "role": "user",
                "content": _build_prompt(signal_type, metadata, listing),
            }],
        )
        return response.content[0].text.strip()
    except Exception as e:
        logger.warning("Claude call failed: %s", e)
        return None


def _fetch_unalerted_signals() -> list[dict]:
    """Signals that don't have a corresponding alert yet."""
    with get_cursor() as cur:
        cur.execute("""
            SELECT
                s.id             AS signal_id,
                s.listing_id,
                s.signal_type,
                s.score,
                s.metadata,
                s.schema_version,
                l.address,
                l.city,
                l.zip_code,
                l.price,
                l.sqft,
                l.beds,
                l.baths::FLOAT,
                l.days_on_market,
                l.price_per_sqft::FLOAT
            FROM signals.signals s
            JOIN processed.listings l ON l.id = s.listing_id
            WHERE NOT EXISTS (
                SELECT 1 FROM signals.alerts a
                WHERE a.signal_id = s.id
            )
            ORDER BY s.created_at ASC
        """)
        cols = [d[0] for d in cur.description]
        rows = []
        for row in cur.fetchall():
            d = dict(zip(cols, row))
            if isinstance(d.get("metadata"), str):
                d["metadata"] = json.loads(d["metadata"])
            elif d.get("metadata") is None:
                d["metadata"] = {}
            rows.append(d)
        return rows


def _write_alert(signal_id: str, listing_id: str, headline: str,
                 recommendation: str, explanation: str | None,
                 schema_version: int = 1) -> None:
    with get_cursor() as cur:
        cur.execute("""
            INSERT INTO signals.alerts
                (listing_id, signal_id, headline, recommendation, explanation, schema_version)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (listing_id, signal_id, headline, recommendation, explanation, schema_version))


def generate_alerts() -> int:
    """
    Convert all unalerted signals into alerts.
    Returns count of alerts created.
    """
    pending = _fetch_unalerted_signals()
    if not pending:
        logger.info("No new signals to alert on")
        return 0

    client = _get_client()
    if not client:
        logger.info(
            "ANTHROPIC_API_KEY not set — alerts will be created without "
            "Claude explanations. Add key to .env to enable."
        )

    created = 0
    for row in pending:
        meta = row["metadata"]
        signal_type = row["signal_type"]

        headline = meta.get("headline", f"{signal_type.replace('_', ' ').title()} detected")
        recommendation = meta.get("recommendation", "Review this listing carefully.")

        listing = {k: row[k] for k in
                   ["zip_code", "price", "sqft", "beds", "baths",
                    "days_on_market", "price_per_sqft"]}

        explanation = _call_claude(signal_type, meta, listing)

        _write_alert(
            signal_id=row["signal_id"],
            listing_id=row["listing_id"],
            headline=headline,
            recommendation=recommendation,
            explanation=explanation,
            schema_version=row.get("schema_version", 1),
        )
        created += 1
        logger.debug("Alert created: %s  %s  explanation=%s",
                     row["listing_id"], signal_type,
                     "yes" if explanation else "no")

    logger.info("Alerts created: %d", created)
    return created
