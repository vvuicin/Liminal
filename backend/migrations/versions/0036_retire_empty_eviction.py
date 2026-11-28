"""Remove unused eviction tables only when the entire set is still empty."""

from alembic import op

revision = "0036_retire_empty_eviction"
down_revision = "0035_resumable_replay_snapshots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        SET LOCAL lock_timeout = '5s';
        LOCK TABLE eviction_assessments, eviction_event_structure_losses, eviction_events
            IN ACCESS EXCLUSIVE MODE;
        DO $check$
        BEGIN
            IF EXISTS (SELECT FROM eviction_assessments)
                OR EXISTS (SELECT FROM eviction_event_structure_losses)
                OR EXISTS (SELECT FROM eviction_events) THEN
                RAISE EXCEPTION 'Retired eviction tables contain data; review before migration';
            END IF;
        END
        $check$;
        DROP TABLE eviction_assessments, eviction_event_structure_losses, eviction_events RESTRICT;
    """)


def downgrade() -> None:
    op.execute("""
        CREATE TABLE eviction_events (
            event_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            affected_corporation_id BIGINT,
            structure_owner_corp_ids BIGINT[] NOT NULL,
            solar_system_id INTEGER NOT NULL REFERENCES wormhole_systems,
            first_loss_at TIMESTAMPTZ NOT NULL,
            last_loss_at TIMESTAMPTZ NOT NULL,
            status TEXT NOT NULL CONSTRAINT eviction_events_status_check CHECK (status IN (
                'structure_lost', 'assessment_pending', 'possible_eviction',
                'likely_evicted', 'residency_maintained', 'uncertain'
            )),
            confidence REAL NOT NULL,
            rationale JSONB NOT NULL,
            last_assessed_at TIMESTAMPTZ,
            pre_loss_metrics JSONB NOT NULL DEFAULT '{}',
            post_loss_metrics JSONB NOT NULL DEFAULT '{}',
            ruleset_id TEXT NOT NULL DEFAULT 'legacy'
        );
        CREATE TABLE eviction_event_structure_losses (
            event_id UUID NOT NULL REFERENCES eviction_events,
            killmail_id BIGINT NOT NULL REFERENCES structure_loss_events(killmail_id),
            ruleset_id TEXT NOT NULL DEFAULT 'legacy',
            PRIMARY KEY(event_id, killmail_id)
        );
        CREATE TABLE eviction_assessments (
            assessment_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            event_id UUID NOT NULL REFERENCES eviction_events,
            assessed_at TIMESTAMPTZ NOT NULL,
            window_start TIMESTAMPTZ NOT NULL,
            window_end TIMESTAMPTZ NOT NULL,
            metrics JSONB NOT NULL,
            conclusion TEXT NOT NULL,
            config_version TEXT NOT NULL,
            ruleset_id TEXT NOT NULL DEFAULT 'legacy'
        );
        CREATE INDEX ix_eviction_events_reassessment
            ON eviction_events(status,last_assessed_at,first_loss_at);
        CREATE INDEX eviction_events_ruleset_system_idx
            ON eviction_events(ruleset_id,solar_system_id,last_loss_at DESC);
    """)
