CREATE TABLE IF NOT EXISTS signals.signals (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id   TEXT NOT NULL,
    signal_type  TEXT NOT NULL,   -- 'undervalued' | 'price_drop_momentum' | 'stale_listing'
    score        NUMERIC(5,3),    -- 0.0–1.0
    metadata     JSONB,
    created_at   TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_signals_listing_id
    ON signals.signals(listing_id);

CREATE INDEX IF NOT EXISTS idx_signals_type_created
    ON signals.signals(signal_type, created_at DESC);

CREATE TABLE IF NOT EXISTS signals.alerts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    listing_id      TEXT NOT NULL,
    signal_id       UUID REFERENCES signals.signals(id),
    headline        TEXT NOT NULL,
    recommendation  TEXT NOT NULL,
    explanation     TEXT,            -- Claude-generated
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alerts_listing_id
    ON signals.alerts(listing_id);

CREATE INDEX IF NOT EXISTS idx_alerts_active_created
    ON signals.alerts(is_active, created_at DESC);

CREATE TABLE IF NOT EXISTS feedback.actions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    alert_id    UUID REFERENCES signals.alerts(id),
    action      TEXT NOT NULL,   -- 'save' | 'dismiss' | 'negative'
    note        TEXT,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_feedback_alert_id
    ON feedback.actions(alert_id);

CREATE OR REPLACE VIEW feedback.signal_performance AS
SELECT
    s.signal_type,
    COUNT(*)                                                                AS total_alerts,
    COUNT(*) FILTER (WHERE f.action = 'save')                             AS saves,
    COUNT(*) FILTER (WHERE f.action = 'dismiss')                          AS dismisses,
    COUNT(*) FILTER (WHERE f.action = 'negative')                         AS negatives,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE f.action = 'negative')
        / NULLIF(COUNT(*), 0), 1
    )                                                                       AS negative_rate_pct
FROM signals.alerts a
JOIN signals.signals s ON s.id = a.signal_id
LEFT JOIN feedback.actions f ON f.alert_id = a.id
GROUP BY s.signal_type;
