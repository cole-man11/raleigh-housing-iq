"""
ETL module — reads raw.listings, validates, normalises, computes derived fields,
upserts to processed.listings, and increments price drop counters.
"""
import logging
from datetime import date, datetime, timezone

import pandas as pd
from pydantic import BaseModel, field_validator, model_validator

from db.connection import get_cursor

logger = logging.getLogger(__name__)

STATUS_MAP = {
    "active listing": "active",
    "active": "active",
    "for sale": "active",
    "sold": "sold",
    "pending": "pending",
    "contingent": "pending",
    "back on market": "active",
    "coming soon": "active",
}


class RawListing(BaseModel):
    id: str
    source: str
    address: str | None = None
    city: str | None = None
    zip_code: str | None = None
    price_raw: str | None = None
    beds: str | None = None
    baths: str | None = None
    sqft: str | None = None
    lot_size_raw: str | None = None
    acre_lot: str | None = None
    year_built: str | None = None
    days_on_market: str | None = None
    status: str | None = None
    sold_date: str | None = None
    property_type: str | None = None
    lat: str | None = None
    lon: str | None = None

    @field_validator("zip_code", mode="before")
    @classmethod
    def clean_zip(cls, v):
        if v is None:
            return None
        return str(v).strip().split("-")[0].zfill(5)


def _to_int(val) -> int | None:
    try:
        if val is None or (isinstance(val, float) and pd.isna(val)):
            return None
        return int(float(str(val).replace(",", "").replace("$", "").strip()))
    except (ValueError, TypeError):
        return None


def _to_float(val) -> float | None:
    try:
        if val is None or (isinstance(val, float) and pd.isna(val)):
            return None
        return float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _to_date(val) -> date | None:
    if not val:
        return None
    for fmt in ("%B %d, %Y", "%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y"):
        try:
            return datetime.strptime(str(val).strip(), fmt).date()
        except ValueError:
            continue
    return None


def _normalise_status(val: str | None) -> str | None:
    if not val:
        return None
    return STATUS_MAP.get(val.strip().lower(), val.strip().lower())


def _lot_to_sqft(raw: RawListing) -> int | None:
    if raw.source == "kaggle" and raw.acre_lot:
        acres = _to_float(raw.acre_lot)
        return int(acres * 43560) if acres else None
    if raw.lot_size_raw:
        s = str(raw.lot_size_raw).lower().replace(",", "")
        try:
            if "acre" in s:
                return int(float(s.split()[0]) * 43560)
            return int(float("".join(c for c in s if c.isdigit() or c == ".")))
        except (ValueError, IndexError):
            return None
    return None


def process_batch(since: datetime | None = None) -> int:
    """
    Process raw.listings that haven't been processed yet (or updated since `since`).
    Upserts to processed.listings. Returns count of rows processed.
    """
    with get_cursor() as cur:
        if since:
            cur.execute(
                """
                SELECT id, source, raw_data
                FROM raw.listings
                WHERE ingested_at > %s
                """,
                (since,),
            )
        else:
            cur.execute("SELECT id, source, raw_data FROM raw.listings")

        rows = cur.fetchall()

    if not rows:
        logger.info("No new rows to process")
        return 0

    logger.info("Processing %d raw listings", len(rows))
    now = datetime.now(timezone.utc)
    processed = 0
    skipped = 0

    with get_cursor() as cur:
        for listing_id, source, raw_data in rows:
            try:
                flat = {"id": listing_id, "source": source, **raw_data}
                listing = RawListing(**{k: v for k, v in flat.items() if k in RawListing.model_fields})

                price = _to_int(raw_data.get("price_raw"))
                sqft = _to_int(raw_data.get("sqft"))

                # Drop rows that can't support any signal — need at minimum price + zip
                if not price or not listing.zip_code:
                    skipped += 1
                    continue

                price_per_sqft = round(price / sqft, 2) if sqft and sqft > 0 else None
                beds = _to_int(raw_data.get("beds"))
                baths = _to_float(raw_data.get("baths"))
                dom = _to_int(raw_data.get("days_on_market"))
                year_built = _to_int(raw_data.get("year_built"))
                lot_sqft = _lot_to_sqft(listing)
                status = _normalise_status(raw_data.get("status"))
                sold_date = _to_date(raw_data.get("sold_date"))
                sold_price = price if status == "sold" else None
                lat = _to_float(raw_data.get("lat"))
                lon = _to_float(raw_data.get("lon"))

                # Count price drops from price_history table
                cur.execute(
                    "SELECT COUNT(*), MAX(detected_at) FROM raw.price_history WHERE listing_id = %s",
                    (listing_id,),
                )
                drop_row = cur.fetchone()
                drop_count = drop_row[0] if drop_row else 0
                last_drop_at = drop_row[1] if drop_row else None

                cur.execute(
                    """
                    INSERT INTO processed.listings (
                        id, address, city, zip_code, price, sqft, beds, baths,
                        lot_sqft, year_built, price_per_sqft, days_on_market,
                        status, sold_price, sold_date, property_type,
                        lat, lon, price_drop_count, last_price_drop_at,
                        source, processed_at, updated_at
                    ) VALUES (
                        %s,%s,%s,%s,%s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s,%s,
                        %s,%s,%s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        price               = EXCLUDED.price,
                        price_per_sqft      = EXCLUDED.price_per_sqft,
                        days_on_market      = EXCLUDED.days_on_market,
                        status              = EXCLUDED.status,
                        sold_price          = EXCLUDED.sold_price,
                        sold_date           = EXCLUDED.sold_date,
                        price_drop_count    = EXCLUDED.price_drop_count,
                        last_price_drop_at  = EXCLUDED.last_price_drop_at,
                        updated_at          = EXCLUDED.updated_at
                    """,
                    (
                        listing_id,
                        raw_data.get("address"),
                        raw_data.get("city"),
                        listing.zip_code,
                        price, sqft, beds, baths,
                        lot_sqft, year_built, price_per_sqft, dom,
                        status, sold_price, sold_date,
                        raw_data.get("property_type"),
                        lat, lon, drop_count, last_drop_at,
                        source, now, now,
                    ),
                )
                processed += 1

            except Exception as e:
                logger.warning("Skipping listing %s: %s", listing_id, e)
                skipped += 1
                continue

    logger.info("ETL complete: %d processed, %d skipped", processed, skipped)
    return processed
