from fastapi import APIRouter, HTTPException

from db.connection import get_cursor

router = APIRouter()


@router.get("/listing/{listing_id}")
def get_listing(listing_id: str):
    with get_cursor() as cur:
        cur.execute("""
            SELECT id, address, city, zip_code, price, sqft, beds,
                   baths::FLOAT, lot_sqft, year_built, price_per_sqft::FLOAT,
                   days_on_market, status, price_drop_count, last_price_drop_at,
                   lat::FLOAT, lon::FLOAT
            FROM processed.listings
            WHERE id = %s
        """, (listing_id,))
        row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Listing not found")

    cols = ["id", "address", "city", "zip_code", "price", "sqft", "beds",
            "baths", "lot_sqft", "year_built", "price_per_sqft",
            "days_on_market", "status", "price_drop_count", "last_price_drop_at",
            "lat", "lon"]
    listing = dict(zip(cols, row))

    if listing.get("last_price_drop_at"):
        listing["last_price_drop_at"] = listing["last_price_drop_at"].isoformat()

    # Attach signals and alerts
    with get_cursor() as cur:
        cur.execute("""
            SELECT
                s.id::TEXT    AS signal_id,
                s.signal_type,
                s.score::FLOAT,
                s.created_at,
                a.id::TEXT    AS alert_id,
                a.headline,
                a.recommendation,
                a.explanation
            FROM signals.signals s
            LEFT JOIN signals.alerts a ON a.signal_id = s.id
            WHERE s.listing_id = %s
            ORDER BY s.created_at DESC
        """, (listing_id,))
        cols = [d[0] for d in cur.description]
        signals = [dict(zip(cols, r)) for r in cur.fetchall()]

    for s in signals:
        if s.get("created_at"):
            s["created_at"] = s["created_at"].isoformat()

    listing["signals"] = signals
    return listing
