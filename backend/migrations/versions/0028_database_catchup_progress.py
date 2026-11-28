"""Persist source-backed live and archive catch-up progress."""

from alembic import op

revision = "0028_database_catchup_progress"
down_revision = "0027_residency_boundary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE ingestion_cursors
          ADD COLUMN target_sequence BIGINT,
          ADD COLUMN pass_start_sequence BIGINT,
          ADD COLUMN target_checked_at TIMESTAMPTZ;
        ALTER TABLE daily_reconciliation_state
          ADD COLUMN catchup_started_at TIMESTAMPTZ,
          ADD COLUMN catchup_updated_at TIMESTAMPTZ,
          ADD COLUMN catchup_total INTEGER NOT NULL DEFAULT 0,
          ADD COLUMN catchup_processed INTEGER NOT NULL DEFAULT 0;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE daily_reconciliation_state
          DROP COLUMN catchup_processed, DROP COLUMN catchup_total,
          DROP COLUMN catchup_updated_at, DROP COLUMN catchup_started_at;
        ALTER TABLE ingestion_cursors
          DROP COLUMN target_checked_at, DROP COLUMN pass_start_sequence,
          DROP COLUMN target_sequence;
    """)
