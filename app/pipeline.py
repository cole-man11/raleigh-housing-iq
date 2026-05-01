"""
Pipeline orchestrator — ingestion → ETL → features → signals → alerts.
Logs each run to raw.pipeline_runs.
"""
import logging
from datetime import datetime, timezone

from db.connection import get_cursor
from modules.ingestion.loader import load_file
from modules.etl.processor import process_batch
from modules.features.compute import run as run_features
from modules.signal.runner import load_model_bundle
from modules.signal.composite import run_composite_signals
from modules.alert.generator import generate_alerts

logger = logging.getLogger(__name__)

_model_bundle: dict | None = None


def _get_model_bundle() -> dict | None:
    global _model_bundle
    if _model_bundle is None:
        _model_bundle = load_model_bundle()
    return _model_bundle


def reload_model() -> None:
    global _model_bundle
    _model_bundle = load_model_bundle()


def _start_run(source_file: str | None, trigger: str) -> int:
    with get_cursor() as cur:
        cur.execute(
            """
            INSERT INTO raw.pipeline_runs (trigger, source_file, started_at)
            VALUES (%s, %s, %s)
            RETURNING id
            """,
            (trigger, source_file, datetime.now(timezone.utc)),
        )
        return cur.fetchone()[0]


def _complete_run(run_id: int, rows_ingested: int, rows_processed: int,
                  signals_fired: int, alerts_created: int) -> None:
    with get_cursor() as cur:
        cur.execute(
            """
            UPDATE raw.pipeline_runs
            SET completed_at   = %s,
                rows_ingested  = %s,
                rows_processed = %s,
                signals_fired  = %s,
                alerts_created = %s,
                status         = 'complete'
            WHERE id = %s
            """,
            (datetime.now(timezone.utc), rows_ingested, rows_processed,
             signals_fired, alerts_created, run_id),
        )


def _fail_run(run_id: int, error: str) -> None:
    with get_cursor() as cur:
        cur.execute(
            """
            UPDATE raw.pipeline_runs
            SET completed_at = %s, error_message = %s, status = 'failed'
            WHERE id = %s
            """,
            (datetime.now(timezone.utc), error[:1000], run_id),
        )


def run_pipeline(source_file: str | None = None, trigger: str = "manual") -> dict:
    """Full pipeline: ingest → ETL → features → signals → alerts."""
    run_id = _start_run(source_file, trigger)
    logger.info("Pipeline run #%d started (trigger=%s, file=%s)",
                run_id, trigger, source_file)

    rows_ingested = rows_processed = signals_fired = alerts_created = 0

    try:
        if source_file:
            rows_ingested = load_file(source_file)

        rows_processed = process_batch()
        run_features()
        signals_fired = run_composite_signals(_get_model_bundle())
        alerts_created = generate_alerts()

        _complete_run(run_id, rows_ingested, rows_processed,
                      signals_fired, alerts_created)
        logger.info(
            "Pipeline run #%d complete — ingested=%d processed=%d "
            "signals=%d alerts=%d",
            run_id, rows_ingested, rows_processed, signals_fired, alerts_created,
        )
        return {
            "run_id": run_id,
            "status": "complete",
            "rows_ingested": rows_ingested,
            "rows_processed": rows_processed,
            "signals_fired": signals_fired,
            "alerts_created": alerts_created,
        }

    except Exception as e:
        logger.exception("Pipeline run #%d failed: %s", run_id, e)
        _fail_run(run_id, str(e))
        raise
