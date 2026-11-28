"""Persist initial residency history checkpoint progress."""

from alembic import op

revision = "0038_foundation_progress"
down_revision = "0037_ingestion_job_health"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE historical_residency_runs
          ADD COLUMN completed_checkpoints INTEGER NOT NULL DEFAULT 0,
          ADD COLUMN total_checkpoints INTEGER NOT NULL DEFAULT 0,
          ADD CONSTRAINT historical_residency_checkpoint_progress
            CHECK (completed_checkpoints >= 0 AND total_checkpoints >= completed_checkpoints);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE historical_residency_runs
          DROP CONSTRAINT historical_residency_checkpoint_progress,
          DROP COLUMN total_checkpoints,
          DROP COLUMN completed_checkpoints;
    """)
