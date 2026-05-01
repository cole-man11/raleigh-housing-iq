"""
Model training script — Phase 2.

Pulls sold listings from the DB, trains a GradientBoostingRegressor to predict
sale price, evaluates with a time-based split, and saves the model bundle to
/models/price_model.pkl.

Run from inside the Docker container:
    docker compose exec app python scripts/train_model.py

Requires at least 10 sold listings for meaningful results.
With real Redfin data (hundreds of sold comps) MAPE should reach 8–12%.
With the 5-row test dataset it will train but MAPE will be unreliable —
load real Redfin data before using signals in production.
"""
import os
import pickle
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_percentage_error
from sklearn.preprocessing import OrdinalEncoder

warnings.filterwarnings("ignore")

MODELS_DIR = Path(os.getenv("MODELS_DIR", "/models"))
MODELS_DIR.mkdir(parents=True, exist_ok=True)
MODEL_PATH = MODELS_DIR / "price_model.pkl"

POSTGRES_URL = os.getenv(
    "POSTGRES_URL", "postgresql://housing:housing@postgres:5432/housing_iq"
)

FEATURE_COLS = ["sqft", "beds", "baths", "lot_sqft", "year_built",
                "zip_code", "zip_median_sold_ppsf"]
TARGET_COL = "sold_price"
MIN_TRAINING_ROWS = 10


def fetch_sold_listings(conn) -> pd.DataFrame:
    query = """
        SELECT
            id,
            zip_code,
            sold_price,
            price                   AS list_price,
            sqft,
            beds,
            baths::FLOAT            AS baths,
            lot_sqft,
            year_built,
            sold_date
        FROM processed.listings
        WHERE status = 'sold'
          AND sold_price IS NOT NULL
          AND sqft > 0
          AND zip_code IS NOT NULL
        ORDER BY sold_date ASC NULLS LAST
    """
    df = pd.read_sql(query, conn)
    print(f"  Fetched {len(df)} sold listings from DB")
    return df


def add_zip_feature(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add zip_median_sold_ppsf: median sold $/sqft for each zip code.
    Uses all sold comps (no lag here — offline training context).
    For each listing, computes median from OTHER listings in same zip
    to avoid direct self-reference leakage.
    """
    df = df.copy()
    df["sold_ppsf"] = df["sold_price"] / df["sqft"]

    zip_medians = {}
    for idx, row in df.iterrows():
        same_zip = df[(df["zip_code"] == row["zip_code"]) & (df.index != idx)]
        if len(same_zip) > 0:
            zip_medians[idx] = same_zip["sold_ppsf"].median()
        else:
            # Only listing in zip — use global median as fallback
            zip_medians[idx] = df["sold_ppsf"].median()

    df["zip_median_sold_ppsf"] = pd.Series(zip_medians)
    return df


def prepare_features(df: pd.DataFrame, encoder: OrdinalEncoder | None = None,
                     fit_encoder: bool = False):
    """
    Clean features and encode zip_code. Returns (X, encoder).
    """
    df = df.copy()

    # Fill missing numerics with column median
    for col in ["sqft", "beds", "baths", "lot_sqft", "year_built",
                "zip_median_sold_ppsf"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
            df[col] = df[col].fillna(df[col].median())

    df["lot_sqft"] = df["lot_sqft"].fillna(0)

    # Encode zip_code
    if encoder is None:
        encoder = OrdinalEncoder(handle_unknown="use_encoded_value",
                                 unknown_value=-1)
    zip_vals = df[["zip_code"]].astype(str)
    if fit_encoder:
        df["zip_code_enc"] = encoder.fit_transform(zip_vals)
    else:
        df["zip_code_enc"] = encoder.transform(zip_vals)

    feature_cols_enc = ["sqft", "beds", "baths", "lot_sqft", "year_built",
                        "zip_code_enc", "zip_median_sold_ppsf"]
    X = df[feature_cols_enc].values
    return X, encoder


def time_split(df: pd.DataFrame, test_frac: float = 0.2):
    """Split by sold_date: oldest rows train, newest rows test."""
    df = df.sort_values("sold_date", na_position="first").reset_index(drop=True)
    split_idx = int(len(df) * (1 - test_frac))
    return df.iloc[:split_idx], df.iloc[split_idx:]


def train(df: pd.DataFrame) -> dict:
    if len(df) < MIN_TRAINING_ROWS:
        print(f"\n  WARNING: Only {len(df)} sold comps available.")
        print(f"  Minimum recommended: {MIN_TRAINING_ROWS}.")
        print("  Model will train but MAPE will be unreliable.")
        print("  Load real Redfin data before using signals in production.\n")

    df = add_zip_feature(df)

    train_df, test_df = time_split(df)
    print(f"  Train rows: {len(train_df)}  |  Test rows: {len(test_df)}")

    if len(train_df) == 0:
        print("  ERROR: No training rows after split. Need more data.")
        sys.exit(1)

    X_train, encoder = prepare_features(train_df, fit_encoder=True)
    y_train = train_df[TARGET_COL].values

    model = GradientBoostingRegressor(
        n_estimators=200,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        min_samples_leaf=2,
        random_state=42,
    )
    model.fit(X_train, y_train)

    # Evaluate
    mape = None
    if len(test_df) > 0:
        X_test, _ = prepare_features(test_df, encoder=encoder, fit_encoder=False)
        y_test = test_df[TARGET_COL].values
        y_pred = model.predict(X_test)
        mape = mean_absolute_percentage_error(y_test, y_pred) * 100
        print(f"\n  MAPE on held-out test set: {mape:.1f}%")
        if mape < 12:
            print("  ✓ Within target (< 12%)")
        else:
            print("  ✗ Above target — more training data will improve this")

        # Show predictions vs actuals
        results = pd.DataFrame({
            "zip": test_df["zip_code"].values,
            "actual": y_test,
            "predicted": y_pred.astype(int),
            "gap_pct": ((y_pred - y_test) / y_pred * 100).round(1),
        })
        print("\n  Test set predictions:")
        print(results.to_string(index=False))
    else:
        print("  No test rows — skipping MAPE eval (need more data for split)")

    # Feature importance
    feature_names = ["sqft", "beds", "baths", "lot_sqft", "year_built",
                     "zip_code", "zip_median_sold_ppsf"]
    importances = pd.Series(model.feature_importances_, index=feature_names)
    print("\n  Feature importances:")
    print(importances.sort_values(ascending=False).to_string())

    bundle = {
        "model": model,
        "encoder": encoder,
        "feature_cols": feature_names,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "training_rows": len(train_df),
        "test_rows": len(test_df),
        "mape": mape,
    }
    return bundle


def main():
    print("=" * 55)
    print("  Raleigh Housing IQ — Model Training")
    print("=" * 55)

    print(f"\n[1/4] Connecting to DB...")
    conn = psycopg2.connect(POSTGRES_URL)
    print("  Connected.")

    print(f"\n[2/4] Fetching sold listings...")
    df = fetch_sold_listings(conn)
    conn.close()

    if len(df) == 0:
        print("  No sold listings found. Run the ingestion pipeline first.")
        sys.exit(1)

    print(f"\n[3/4] Training model...")
    bundle = train(df)

    print(f"\n[4/4] Saving model to {MODEL_PATH}...")
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(bundle, f)
    print(f"  Saved. ({MODEL_PATH.stat().st_size / 1024:.1f} KB)")

    print("\n" + "=" * 55)
    print(f"  Done. Trained on {bundle['training_rows']} rows.")
    if bundle["mape"]:
        print(f"  MAPE: {bundle['mape']:.1f}%")
    print(f"  Model path: {MODEL_PATH}")
    print("=" * 55)


if __name__ == "__main__":
    main()
