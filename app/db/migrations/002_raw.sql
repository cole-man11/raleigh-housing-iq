CREATE TABLE IF NOT EXISTS raw.listings (
    id           TEXT PRIMARY KEY,
    source       TEXT NOT NULL,       -- 'redfin' | 'kaggle'
    raw_data     JSONB NOT NULL,
    ingested_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw.price_history (
    id           SERIAL PRIMARY KEY,
    listing_id   TEXT REFERENCES raw.listings(id),
    price        INTEGER NOT NULL,
    recorded_at  TIMESTAMPTZ NOT NULL,   -- timestamp of the CSV snapshot
    detected_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS raw.pipeline_runs (
    id              SERIAL PRIMARY KEY,
    trigger         TEXT NOT NULL,        -- 'file_drop' | 'manual'
    source_file     TEXT,
    started_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    rows_ingested   INTEGER,
    rows_processed  INTEGER,
    signals_fired   INTEGER,
    alerts_created  INTEGER,
    error_message   TEXT,
    status          TEXT DEFAULT 'running'  -- 'running' | 'complete' | 'failed'
);

CREATE INDEX IF NOT EXISTS idx_price_history_listing_id
    ON raw.price_history(listing_id);

CREATE INDEX IF NOT EXISTS idx_pipeline_runs_started_at
    ON raw.pipeline_runs(started_at DESC);
