"""Add permanent, explainable historical residency reconstruction records."""
from alembic import op


revision = "0013_historical_residency"
down_revision = "0012_initial_intel_bootstrap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE historical_residency_runs (
      run_key TEXT PRIMARY KEY,
      lookback_days INTEGER NOT NULL CHECK (lookback_days > 0),
      requested_start_day DATE NOT NULL,
      requested_end_day DATE NOT NULL,
      status TEXT NOT NULL CHECK (status IN ('running','failed','completed')),
      started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
      completed_at TIMESTAMPTZ,
      failure_summary TEXT,
      CHECK (requested_start_day <= requested_end_day)
    );
    CREATE TABLE residency_observations (
      entity_type TEXT NOT NULL CHECK (entity_type IN ('corporation','character')),
      entity_id BIGINT NOT NULL,
      solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems(solar_system_id),
      observed_at TIMESTAMPTZ NOT NULL,
      window_start DATE NOT NULL,
      window_end DATE NOT NULL,
      direct_score REAL NOT NULL DEFAULT 0,
      corporation_score REAL NOT NULL DEFAULT 0,
      score REAL NOT NULL,
      confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
      disposition TEXT NOT NULL,
      everef_covered_days INTEGER NOT NULL DEFAULT 0 CHECK (everef_covered_days >= 0),
      coverage_ratio REAL NOT NULL DEFAULT 0 CHECK (coverage_ratio >= 0 AND coverage_ratio <= 1),
      evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
      config_version TEXT NOT NULL,
      PRIMARY KEY (entity_type,entity_id,solar_system_id,observed_at,config_version),
      CHECK (entity_type <> 'corporation' OR entity_id >= 2000000),
      CHECK (window_start <= window_end)
    );
    ALTER TABLE residency_history
      ADD COLUMN first_observed_at TIMESTAMPTZ,
      ADD COLUMN last_observed_at TIMESTAMPTZ,
      ADD COLUMN departure_reason TEXT,
      ADD COLUMN departure_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
      ADD COLUMN last_evaluated_covered_day DATE;
    ALTER TABLE residency_history
      ADD CONSTRAINT residency_history_entity_type_check
        CHECK (entity_type IN ('corporation','character')),
      ADD CONSTRAINT residency_history_corporation_check
        CHECK (entity_type <> 'corporation' OR entity_id >= 2000000),
      ADD CONSTRAINT residency_history_status_check
        CHECK (status IN ('current_resident','former_resident','likely_moved_out','likely_evicted','historical_last_observed'));
    CREATE INDEX residency_history_system_timeline_idx
      ON residency_history(solar_system_id,valid_from DESC);
    CREATE INDEX residency_history_entity_timeline_idx
      ON residency_history(entity_type,entity_id,valid_from DESC);
    CREATE INDEX residency_observations_system_timeline_idx
      ON residency_observations(solar_system_id,observed_at DESC);
    """)


def downgrade() -> None:
    op.execute("""
    DROP TABLE residency_observations;
    DROP TABLE historical_residency_runs;
    ALTER TABLE residency_history
      DROP CONSTRAINT residency_history_status_check,
      DROP CONSTRAINT residency_history_corporation_check,
      DROP CONSTRAINT residency_history_entity_type_check,
      DROP COLUMN last_evaluated_covered_day,
      DROP COLUMN departure_evidence,
      DROP COLUMN departure_reason,
      DROP COLUMN last_observed_at,
      DROP COLUMN first_observed_at;
    """)
