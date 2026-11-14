"""Create partitioned combat storage and permanent intelligence records."""
from alembic import op

revision = "0002_core_schema"
down_revision = "0001_wormhole_systems"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE EXTENSION IF NOT EXISTS pgcrypto;
    CREATE TYPE resolution_status AS ENUM ('pending','resolved','unresolvable');
    CREATE TABLE characters (character_id BIGINT PRIMARY KEY, name TEXT, resolution_status resolution_status NOT NULL DEFAULT 'pending', resolved_at TIMESTAMPTZ);
    CREATE TABLE corporations (corporation_id BIGINT PRIMARY KEY, name TEXT, alliance_id BIGINT, is_npc BOOLEAN NOT NULL, resolution_status resolution_status NOT NULL DEFAULT 'pending', resolved_at TIMESTAMPTZ, CHECK (is_npc = (corporation_id < 2000000)));
    CREATE TABLE alliances (alliance_id BIGINT PRIMARY KEY, name TEXT, resolution_status resolution_status NOT NULL DEFAULT 'pending', resolved_at TIMESTAMPTZ);
    CREATE TABLE character_corporation_memberships (character_id BIGINT NOT NULL REFERENCES characters, corporation_id BIGINT NOT NULL REFERENCES corporations, valid_from TIMESTAMPTZ NOT NULL, valid_to TIMESTAMPTZ, source TEXT NOT NULL, confidence REAL NOT NULL, PRIMARY KEY(character_id,corporation_id,valid_from));
    CREATE TABLE killmails (
      killmail_id BIGINT NOT NULL, occurred_at TIMESTAMPTZ NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems(solar_system_id), killmail_hash TEXT NOT NULL, source_name TEXT NOT NULL, source_key TEXT, retrieved_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP, payload_hash TEXT NOT NULL, normalized_version TEXT NOT NULL, raw_json JSONB, PRIMARY KEY(killmail_id,occurred_at)
    ) PARTITION BY RANGE (occurred_at);
    CREATE TABLE killmail_participants (
      killmail_id BIGINT NOT NULL, occurred_at TIMESTAMPTZ NOT NULL, participant_index SMALLINT NOT NULL, role TEXT NOT NULL, character_id BIGINT, corporation_id BIGINT, alliance_id BIGINT, ship_type_id INTEGER, ship_group_id INTEGER, is_home_utility_signal BOOLEAN NOT NULL DEFAULT FALSE, event_corporation_id BIGINT, event_alliance_id BIGINT, PRIMARY KEY(killmail_id,occurred_at,participant_index)
    ) PARTITION BY RANGE (occurred_at);
    CREATE TABLE character_system_daily (
      character_id BIGINT NOT NULL, corporation_id BIGINT, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, day DATE NOT NULL, kills INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, utility_losses INTEGER NOT NULL DEFAULT 0, encounters INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(character_id,solar_system_id,day)
    ) PARTITION BY RANGE (day);
    CREATE TABLE corp_system_daily (
      corporation_id BIGINT NOT NULL CHECK(corporation_id >= 2000000), alliance_id BIGINT, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, day DATE NOT NULL, kills INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0, utility_losses INTEGER NOT NULL DEFAULT 0, structure_losses INTEGER NOT NULL DEFAULT 0, encounters INTEGER NOT NULL DEFAULT 0, active_pilot_ids BIGINT[] NOT NULL DEFAULT '{}', PRIMARY KEY(corporation_id,solar_system_id,day)
    ) PARTITION BY RANGE (day);
    CREATE TABLE data_coverage_daily (solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, day DATE NOT NULL, everef_imported BOOLEAN NOT NULL DEFAULT FALSE, r2z2_count INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(solar_system_id,day));
    CREATE TABLE corp_residency_scores (corporation_id BIGINT NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, config_version TEXT NOT NULL, score REAL NOT NULL, confidence REAL NOT NULL, system_concentration_ratio REAL NOT NULL, feature_breakdown JSONB NOT NULL, computed_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(corporation_id,solar_system_id,config_version));
    CREATE TABLE character_home_scores (character_id BIGINT NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, config_version TEXT NOT NULL, direct_score REAL NOT NULL, corporation_score REAL NOT NULL, candidate_rank SMALLINT NOT NULL, rationale JSONB NOT NULL, computed_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(character_id,solar_system_id,config_version));
    CREATE TABLE character_mobility_metrics (character_id BIGINT NOT NULL, window_days SMALLINT NOT NULL, metrics JSONB NOT NULL, computed_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(character_id,window_days));
    CREATE TABLE character_operating_profiles (character_id BIGINT NOT NULL, window_days SMALLINT NOT NULL, classification TEXT NOT NULL, confidence REAL NOT NULL, explanation JSONB NOT NULL, computed_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(character_id,window_days));
    CREATE TABLE residency_history (history_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), entity_type TEXT NOT NULL, entity_id BIGINT NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, valid_from TIMESTAMPTZ NOT NULL, valid_to TIMESTAMPTZ, status TEXT NOT NULL, confidence REAL NOT NULL, summary_evidence JSONB NOT NULL, config_version TEXT NOT NULL);
    CREATE TABLE structure_loss_events (killmail_id BIGINT UNIQUE NOT NULL, occurred_at TIMESTAMPTZ NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, owner_corporation_id BIGINT, owner_alliance_id BIGINT, structure_type_id INTEGER NOT NULL, structure_tier TEXT NOT NULL, co_defender_corp_ids BIGINT[] NOT NULL DEFAULT '{}', attacker_summary JSONB NOT NULL DEFAULT '{}');
    CREATE TABLE eviction_events (event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), affected_corporation_id BIGINT, structure_owner_corp_ids BIGINT[] NOT NULL, solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems, first_loss_at TIMESTAMPTZ NOT NULL, last_loss_at TIMESTAMPTZ NOT NULL, status TEXT NOT NULL, confidence REAL NOT NULL, rationale JSONB NOT NULL);
    CREATE TABLE eviction_event_structure_losses (event_id UUID NOT NULL REFERENCES eviction_events, killmail_id BIGINT NOT NULL REFERENCES structure_loss_events(killmail_id), PRIMARY KEY(event_id,killmail_id));
    CREATE TABLE eviction_assessments (assessment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), event_id UUID NOT NULL REFERENCES eviction_events, assessed_at TIMESTAMPTZ NOT NULL, window_start TIMESTAMPTZ NOT NULL, window_end TIMESTAMPTZ NOT NULL, metrics JSONB NOT NULL, conclusion TEXT NOT NULL, config_version TEXT NOT NULL);
    CREATE SCHEMA private_follow;
    CREATE TABLE private_follow.users (user_id UUID PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE private_follow.authorized_characters (character_id BIGINT PRIMARY KEY, user_id UUID NOT NULL REFERENCES private_follow.users, character_name TEXT NOT NULL);
    CREATE TABLE private_follow.oauth_tokens (character_id BIGINT PRIMARY KEY REFERENCES private_follow.authorized_characters, encrypted_access_token BYTEA NOT NULL, encrypted_refresh_token BYTEA NOT NULL, expires_at TIMESTAMPTZ NOT NULL, scopes TEXT[] NOT NULL, revoked_at TIMESTAMPTZ);
    CREATE TABLE private_follow.follow_sessions (session_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), user_id UUID NOT NULL REFERENCES private_follow.users, character_id BIGINT NOT NULL REFERENCES private_follow.authorized_characters, enabled BOOLEAN NOT NULL DEFAULT TRUE, last_client_heartbeat_at TIMESTAMPTZ NOT NULL, last_poll_at TIMESTAMPTZ, last_status TEXT);
    CREATE TABLE private_follow.follow_location_events (event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(), session_id UUID NOT NULL REFERENCES private_follow.follow_sessions, observed_at TIMESTAMPTZ NOT NULL, solar_system_id INTEGER NOT NULL);
    """)
    op.execute("""
    CREATE OR REPLACE FUNCTION ensure_liminal_monthly_partitions(month_start DATE) RETURNS VOID LANGUAGE plpgsql AS $$
    DECLARE next_month DATE := (month_start + INTERVAL '1 month')::date; suffix TEXT := to_char(month_start,'YYYY_MM');
    BEGIN
      EXECUTE format('CREATE TABLE IF NOT EXISTS killmails_%s PARTITION OF killmails FOR VALUES FROM (%L) TO (%L)',suffix,month_start,next_month);
      EXECUTE format('CREATE TABLE IF NOT EXISTS killmail_participants_%s PARTITION OF killmail_participants FOR VALUES FROM (%L) TO (%L)',suffix,month_start,next_month);
      EXECUTE format('CREATE TABLE IF NOT EXISTS character_system_daily_%s PARTITION OF character_system_daily FOR VALUES FROM (%L) TO (%L)',suffix,month_start,next_month);
      EXECUTE format('CREATE TABLE IF NOT EXISTS corp_system_daily_%s PARTITION OF corp_system_daily FOR VALUES FROM (%L) TO (%L)',suffix,month_start,next_month);
    END $$;
    SELECT ensure_liminal_monthly_partitions(date_trunc('month', CURRENT_DATE - INTERVAL '1 month')::date);
    SELECT ensure_liminal_monthly_partitions(date_trunc('month', CURRENT_DATE)::date);
    SELECT ensure_liminal_monthly_partitions(date_trunc('month', CURRENT_DATE + INTERVAL '1 month')::date);
    """)


def downgrade() -> None:
    op.execute("DROP SCHEMA private_follow CASCADE; DROP TABLE eviction_assessments, eviction_event_structure_losses, eviction_events, structure_loss_events, residency_history, character_operating_profiles, character_mobility_metrics, character_home_scores, corp_residency_scores, data_coverage_daily, corp_system_daily, character_system_daily, killmail_participants, killmails, character_corporation_memberships, alliances, corporations, characters CASCADE; DROP FUNCTION ensure_liminal_monthly_partitions(DATE); DROP TYPE resolution_status;")
