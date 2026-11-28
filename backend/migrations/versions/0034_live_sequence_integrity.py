"""Preserve a verified live target and count each live killmail once."""

from alembic import op

revision = "0034_live_sequence_integrity"
down_revision = "0033_historical_archive_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE ingestion_cursors ADD COLUMN target_regressed BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE killmails ADD COLUMN live_observed BOOLEAN;
        ALTER TABLE killmails ALTER COLUMN live_observed SET DEFAULT FALSE;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE killmails DROP COLUMN live_observed;
        ALTER TABLE ingestion_cursors DROP COLUMN target_regressed;
    """)
