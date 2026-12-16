CREATE TABLE IF NOT EXISTS spot_health_runs (
    id          BIGSERIAL PRIMARY KEY,
    spot_id     UUID NOT NULL REFERENCES spots(id) ON DELETE CASCADE,
    component   VARCHAR(32) NOT NULL CHECK (component IN ('weather_fetch', 'wetness_calculation')),
    succeeded   BOOLEAN NOT NULL,
    error       TEXT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS spot_health_runs_recent_idx
    ON spot_health_runs (spot_id, component, recorded_at DESC);
