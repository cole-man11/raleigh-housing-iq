ALTER TABLE raw.pipeline_runs
    ADD COLUMN IF NOT EXISTS alerts_created INTEGER;
