"""Namespace derived history so a candidate can be built beside the active view."""

from alembic import op

revision = "0017_versioned_replay_projection"
down_revision = "0016_pending_name_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE active_history_ruleset (
      singleton BOOLEAN PRIMARY KEY DEFAULT true CHECK (singleton),
      ruleset_id TEXT NOT NULL,
      promoted_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
    );
    INSERT INTO active_history_ruleset(singleton,ruleset_id) VALUES (true,'legacy');
    ALTER TABLE corp_residency_scores
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE corp_residency_scores DROP CONSTRAINT corp_residency_scores_pkey;
    ALTER TABLE corp_residency_scores ADD PRIMARY KEY
      (corporation_id,solar_system_id,config_version,ruleset_id);
    ALTER TABLE character_home_scores
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE character_home_scores DROP CONSTRAINT character_home_scores_pkey;
    ALTER TABLE character_home_scores ADD PRIMARY KEY
      (character_id,solar_system_id,config_version,ruleset_id);
    ALTER TABLE residency_observations
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE residency_observations DROP CONSTRAINT residency_observations_pkey;
    ALTER TABLE residency_observations ADD PRIMARY KEY
      (entity_type,entity_id,solar_system_id,observed_at,config_version,ruleset_id);
    ALTER TABLE residency_history
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    CREATE INDEX residency_history_ruleset_system_idx
      ON residency_history(ruleset_id,solar_system_id,valid_from DESC);
    CREATE INDEX residency_history_ruleset_entity_idx
      ON residency_history(ruleset_id,entity_type,entity_id,valid_from DESC);
    ALTER TABLE structure_loss_correlations
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE structure_loss_correlations
      DROP CONSTRAINT structure_loss_correlations_pkey;
    ALTER TABLE structure_loss_correlations
      ADD PRIMARY KEY(killmail_id,ruleset_id);
    CREATE INDEX structure_loss_correlations_ruleset_idx
      ON structure_loss_correlations(ruleset_id,affected_corporation_id);
    ALTER TABLE eviction_events
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    CREATE INDEX eviction_events_ruleset_system_idx
      ON eviction_events(ruleset_id,solar_system_id,last_loss_at DESC);
    ALTER TABLE eviction_event_structure_losses
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    ALTER TABLE eviction_assessments
      ADD COLUMN ruleset_id TEXT NOT NULL DEFAULT 'legacy';
    """)


def downgrade() -> None:
    raise RuntimeError("Versioned historical projections must be purged explicitly before downgrade")
