"""
Ingestion module — reads Redfin TSV or Kaggle CSV, deduplicates, writes raw schema.
Detects price changes against processed.listings and records them in raw.price_history.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from db.connection import get_cursor

logger = logging.getLogger(__name__)

# Redfin bulk export column → internal name
REDFIN_COL_MAP = {
    "MLS#": "id",
    "ADDRESS": "address",
    "CITY": "city",
    "STATE OR PROVINCE": "state",
    "ZIP OR POSTAL CODE": "zip_code",
    "PRICE": "price_raw",
    "BEDS": "beds",
    "BATHS": "baths",
    "SQUARE FEET": "sqft",
    "LOT SIZE": "lot_size_raw",
    "YEAR BUILT": "year_built",
    "DAYS ON MARKET": "days_on_market",
    "STATUS": "status",
    "SALE TYPE": "sale_type",
    "SOLD DATE": "sold_date",
    "PROPERTY TYPE": "property_type",
    "LATITUDE": "lat",
    "LONGITUDE": "lon",
    "URL": "url",
}

# Kaggle "USA Real Estate Dataset" column → internal name
KAGGLE_COL_MAP = {
    "status": "status",
    "price": "price_raw",
    "bed": "beds",
    "bath": "baths",
    "acre_lot": "acre_lot",
    "street": "address",
    "city": "city",
    "state": "state",
    "zip_code": "zip_code",
    "house_size": "sqft",
    "prev_sold_date": "sold_date",
}

# Only ingest these property types from Redfin
ALLOWED_PROPERTY_TYPES = {
    "Single Family Residential",
    "Townhouse",
    "Condo/Co-op",
}

# Triangle-area cities (broad net — zip filtering is more reliable)
TRIANGLE_CITIES = {
    "raleigh", "cary", "durham", "chapel hill", "apex", "morrisville",
    "wake forest", "fuquay-varina", "fuquay varina", "garner", "holly springs",
    "knightdale", "wendell", "zebulon", "pittsboro", "hillsborough",
    "clayton", "smithfield", "sanford",
}


def _detect_source(df: pd.DataFrame) -> str:
    """Infer source format from column names."""
    cols = {c.strip().upper() for c in df.columns}
    if "MLS#" in cols or "SALE TYPE" in cols:
        return "redfin"
    if "brokered_by" in df.columns or "acre_lot" in df.columns:
        return "kaggle"
    raise ValueError(f"Unrecognised file format. Columns: {list(df.columns)[:10]}")


def _parse_price(val) -> int | None:
    """'$450,000' or 450000.0 → 450000"""
    if pd.isna(val):
        return None
    s = str(val).replace("$", "").replace(",", "").strip()
    try:
        return int(float(s))
    except (ValueError, OverflowError):
        return None


def _parse_sqft(val) -> int | None:
    """'1,850' or 1850.0 → 1850. Returns None if unparseable."""
    if pd.isna(val):
        return None
    s = str(val).replace(",", "").strip()
    try:
        v = float(s)
        return int(v) if v > 0 else None
    except ValueError:
        return None


def _lot_to_sqft(val, source: str) -> int | None:
    """Convert lot size to sqft. Redfin uses sqft strings; Kaggle uses acres."""
    if pd.isna(val):
        return None
    if source == "kaggle":
        try:
            return int(float(val) * 43560)
        except (ValueError, TypeError):
            return None
    # Redfin: value may be "0.25 acres" or "2,500 Sq. Ft."
    s = str(val).lower().replace(",", "").strip()
    try:
        if "acre" in s:
            return int(float(s.split()[0]) * 43560)
        numeric = float("".join(c for c in s if c.isdigit() or c == "."))
        return int(numeric)
    except (ValueError, IndexError):
        return None


def _make_kaggle_id(row: dict) -> str:
    """Stable ID for Kaggle rows (no MLS#): hash of address + zip + price."""
    key = f"{row.get('address','')}|{row.get('zip_code','')}|{row.get('price_raw','')}|nc"
    return "kg-" + hashlib.md5(key.encode()).hexdigest()[:12]


def _normalise_redfin(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={k: v for k, v in REDFIN_COL_MAP.items() if k in df.columns})
    logger.info("After rename — columns: %s", list(df.columns))

    # State filter — keep NC rows or rows with no state value
    if "state" in df.columns:
        state_vals = df["state"].str.strip().str.upper()
        logger.info("Unique state values (raw repr): %s",
                    [repr(v) for v in df["state"].dropna().unique()[:5].tolist()])
        mask = state_vals.isin(["NC", "N.C."]) | state_vals.isna()
        filtered = df[mask]
        if len(filtered) == 0 and len(df) > 0:
            logger.warning("State filter dropped all %d rows — skipping state filter, keeping all", len(df))
        else:
            df = filtered
            logger.info("After state filter — %d rows remain", len(df))
    else:
        logger.warning("No 'state' column found after rename — skipping state filter")

    if "property_type" in df.columns:
        df = df[df["property_type"].isin(ALLOWED_PROPERTY_TYPES)]
        logger.info("After property_type filter — %d rows remain", len(df))

    if len(df) == 0:
        logger.warning("All rows filtered out during normalisation")
        return df

    df["id"] = "rf-" + df["id"].astype(str).str.strip()
    df["source"] = "redfin"
    return df


def _normalise_kaggle(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns={k: v for k, v in KAGGLE_COL_MAP.items() if k in df.columns})
    # Filter to NC only
    if "state" in df.columns:
        df = df[df["state"].str.strip().str.lower().isin(["north carolina", "nc"])]
    df["source"] = "kaggle"
    # Generate stable IDs after rename
    df["id"] = df.apply(_make_kaggle_id, axis=1)
    return df


def load_file(path: str | Path) -> int:
    """
    Load a Redfin TSV or Kaggle CSV into raw.listings.
    Detects price changes for existing listings and writes raw.price_history.
    Returns number of rows ingested.
    """
    path = Path(path)
    logger.info("Loading file: %s", path.name)

    # Detect separator — handle extensions like .tsv000 (Windows duplicate rename)
    name_lower = path.name.lower()
    sep = "\t" if ("tsv" in name_lower or name_lower.endswith(".txt")) else ","
    df = pd.read_csv(path, sep=sep, dtype=str, low_memory=False,
                     index_col=False, on_bad_lines="warn")
    df.columns = df.columns.str.strip()

    source = _detect_source(df)
    logger.info("Detected source format: %s (%d rows)", source, len(df))

    if source == "redfin":
        df = _normalise_redfin(df)
    else:
        df = _normalise_kaggle(df)

    df["price_raw"] = df.get("price_raw", pd.Series(dtype=str))
    now = datetime.now(timezone.utc)
    rows_inserted = 0
    rows_price_changed = 0

    with get_cursor() as cur:
        # Fetch existing prices for listings in this file to detect changes
        ids = df["id"].dropna().unique().tolist()
        if ids:
            cur.execute(
                "SELECT id, price FROM processed.listings WHERE id = ANY(%s)", (ids,)
            )
            existing_prices = {row[0]: row[1] for row in cur.fetchall()}
        else:
            existing_prices = {}

        for _, row in df.iterrows():
            lid = row.get("id")
            if not lid or pd.isna(lid):
                continue

            price = _parse_price(row.get("price_raw"))
            raw_data = {k: (None if pd.isna(v) else v) for k, v in row.to_dict().items()}

            # Upsert raw listing
            cur.execute(
                """
                INSERT INTO raw.listings (id, source, raw_data, ingested_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                    SET raw_data = EXCLUDED.raw_data,
                        ingested_at = EXCLUDED.ingested_at
                """,
                (lid, row.get("source", source), json.dumps(raw_data), now),
            )
            rows_inserted += 1

            # Price change detection
            if price is not None and lid in existing_prices:
                prev_price = existing_prices[lid]
                if prev_price is not None and price < prev_price:
                    cur.execute(
                        """
                        INSERT INTO raw.price_history (listing_id, price, recorded_at)
                        VALUES (%s, %s, %s)
                        """,
                        (lid, price, now),
                    )
                    rows_price_changed += 1

    logger.info(
        "Ingested %d rows from %s (%d price drops detected)",
        rows_inserted, path.name, rows_price_changed,
    )
    return rows_inserted
