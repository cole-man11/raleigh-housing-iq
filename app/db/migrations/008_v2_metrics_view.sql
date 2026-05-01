-- Replace signal_performance view to report on v2 signals only
-- Must drop first — CREATE OR REPLACE cannot rename existing columns
DROP VIEW IF EXISTS feedback.signal_performance;
CREATE VIEW feedback.signal_performance AS
SELECT
    s.signal_type                                                           AS alert_type,
    COUNT(*)                                                                AS total_alerts,
    COUNT(*) FILTER (WHERE f.action = 'save')                             AS saves,
    COUNT(*) FILTER (WHERE f.action = 'dismiss')                          AS dismisses,
    COUNT(*) FILTER (WHERE f.action = 'negative')                         AS negatives,
    ROUND(100.0 * COUNT(*) FILTER (WHERE f.action = 'save')
          / NULLIF(COUNT(*), 0), 1)                                       AS save_rate_pct,
    ROUND(100.0 * COUNT(*) FILTER (WHERE f.action = 'negative')
          / NULLIF(COUNT(*), 0), 1)                                       AS flag_rate_pct,
    CASE
        WHEN ROUND(100.0 * COUNT(*) FILTER (WHERE f.action = 'negative')
             / NULLIF(COUNT(*), 0), 1) > 15
        THEN 'Consider raising threshold — flag rate exceeds 15%'
        ELSE 'OK'
    END                                                                     AS recommendation
FROM signals.alerts a
JOIN signals.signals s   ON s.id  = a.signal_id
LEFT JOIN feedback.actions f ON f.alert_id = a.id
WHERE a.schema_version = 2
  AND a.deprecated_at IS NULL
GROUP BY s.signal_type;
