"""Add distilled metric snapshots to permanent eviction events."""
from alembic import op

revision = "0011_eviction_assessment_fields"
down_revision = "0010_structure_loss_correlations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE eviction_events
          ADD COLUMN IF NOT EXISTS last_assessed_at TIMESTAMPTZ,
          ADD COLUMN IF NOT EXISTS pre_loss_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
          ADD COLUMN IF NOT EXISTS post_loss_metrics JSONB NOT NULL DEFAULT '{}'::jsonb;
        ALTER TABLE eviction_events
          ADD CONSTRAINT eviction_events_status_check CHECK (status IN (
            'structure_lost', 'assessment_pending', 'possible_eviction',
            'likely_evicted', 'residency_maintained', 'uncertain'
          ));
        CREATE INDEX ix_eviction_events_reassessment
          ON eviction_events(status,last_assessed_at,first_loss_at);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX ix_eviction_events_reassessment;
        ALTER TABLE eviction_events DROP CONSTRAINT eviction_events_status_check;
        ALTER TABLE eviction_events DROP COLUMN post_loss_metrics,
          DROP COLUMN pre_loss_metrics, DROP COLUMN last_assessed_at;
        """
    )
