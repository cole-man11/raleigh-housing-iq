-- Phase 5: soft-deprecation pattern for signal architecture migration

-- Add schema version to signals and alerts
ALTER TABLE signals.signals ADD COLUMN IF NOT EXISTS schema_version INTEGER DEFAULT 1;
ALTER TABLE signals.alerts  ADD COLUMN IF NOT EXISTS schema_version INTEGER DEFAULT 1;

-- Add soft-delete column to alerts
ALTER TABLE signals.alerts ADD COLUMN IF NOT EXISTS deprecated_at TIMESTAMPTZ;

-- Soft-deprecate all existing v1 alerts
-- Data is preserved and queryable; feed filters on deprecated_at IS NULL
UPDATE signals.alerts SET deprecated_at = NOW() WHERE schema_version = 1;

-- Add signal_version to feedback for clean metrics separation
ALTER TABLE feedback.actions ADD COLUMN IF NOT EXISTS signal_version INTEGER DEFAULT 1;

-- Index for feed query performance
CREATE INDEX IF NOT EXISTS idx_alerts_active_v2
    ON signals.alerts(is_active, deprecated_at, created_at DESC);
