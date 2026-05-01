import json
from typing import Optional

from fastapi import APIRouter, Query

from db.connection import get_cursor

router = APIRouter()


@router.get("/alerts")
def get_alerts(
    zip_code: Optional[str] = Query(None),
    signal_type: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    filters = ["a.is_active = TRUE", "a.deprecated_at IS NULL"]
    params: list = []

    if zip_code:
        filters.append("l.zip_code = %s")
        params.append(zip_code)
    if signal_type:
        filters.append("s.signal_type = %s")
        params.append(signal_type)

    where = "WHERE " + " AND ".join(filters)

    with get_cursor() as cur:
        # Total count
        cur.execute(f"""
            SELECT COUNT(*)
            FROM signals.alerts a
            JOIN signals.signals s  ON s.id  = a.signal_id
            JOIN processed.listings l ON l.id = a.listing_id
            {where}
        """, params)
        total = cur.fetchone()[0]

        # Paginated results
        cur.execute(f"""
            SELECT
                a.id                        AS alert_id,
                a.headline,
                a.recommendation,
                a.explanation,
                a.created_at,
                s.signal_type,
                s.score::FLOAT              AS score,
                l.id                        AS listing_id,
                l.address,
                l.city,
                l.zip_code,
                l.price,
                l.sqft,
                l.beds,
                l.baths::FLOAT,
                l.days_on_market,
                l.price_per_sqft::FLOAT,
                l.price_drop_count
            FROM signals.alerts a
            JOIN signals.signals s    ON s.id  = a.signal_id
            JOIN processed.listings l ON l.id  = a.listing_id
            {where}
            ORDER BY a.created_at DESC
            LIMIT %s OFFSET %s
        """, params + [limit, offset])

        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]

    alerts = []
    for r in rows:
        alerts.append({
            "alert_id": str(r["alert_id"]),
            "signal_type": r["signal_type"],
            "score": r["score"],
            "headline": r["headline"],
            "recommendation": r["recommendation"],
            "explanation": r["explanation"],
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "listing": {
                "id": r["listing_id"],
                "address": r["address"],
                "city": r["city"],
                "zip_code": r["zip_code"],
                "price": r["price"],
                "sqft": r["sqft"],
                "beds": r["beds"],
                "baths": r["baths"],
                "days_on_market": r["days_on_market"],
                "price_per_sqft": r["price_per_sqft"],
                "price_drop_count": r["price_drop_count"],
            },
        })

    return {"alerts": alerts, "total": total, "limit": limit, "offset": offset}
