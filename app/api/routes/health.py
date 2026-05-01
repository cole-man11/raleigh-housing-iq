from datetime import datetime

from fastapi import APIRouter

from db.connection import get_cursor
from pipeline import reload_model, run_pipeline

router = APIRouter()


@router.get("/health")
def health():
    with get_cursor() as cur:
        cur.execute("""
            SELECT id, status, started_at, completed_at,
                   rows_ingested, rows_processed, signals_fired, source_file
            FROM raw.pipeline_runs
            ORDER BY started_at DESC
            LIMIT 1
        """)
        row = cur.fetchone()

        cur.execute("SELECT COUNT(*) FROM processed.listings WHERE status = 'active'")
        active_listings = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM features.listing_features")
        listings_with_features = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM signals.signals")
        total_signals = cur.fetchone()[0]

        cur.execute("""
            SELECT signal_type, COUNT(*)
            FROM signals.signals
            GROUP BY signal_type
        """)
        signals_by_type = {r[0]: r[1] for r in cur.fetchall()}

    last_run = None
    if row:
        last_run = {
            "run_id": row[0],
            "status": row[1],
            "started_at": row[2].isoformat() if row[2] else None,
            "completed_at": row[3].isoformat() if row[3] else None,
            "rows_ingested": row[4],
            "rows_processed": row[5],
            "signals_fired": row[6],
            "source_file": row[7],
        }

    return {
        "status": "ok",
        "active_listings": active_listings,
        "listings_with_features": listings_with_features,
        "total_signals": total_signals,
        "signals_by_type": signals_by_type,
        "last_pipeline_run": last_run,
        "timestamp": datetime.utcnow().isoformat(),
    }


@router.post("/pipeline/run")
def trigger_pipeline(source_file: str | None = None):
    """Manually trigger the full pipeline."""
    result = run_pipeline(source_file=source_file, trigger="manual")
    return result


@router.post("/model/reload")
def trigger_model_reload():
    """Reload model from disk without restarting the app."""
    reload_model()
    return {"status": "ok", "message": "Model reloaded from disk"}
