"""Persist archive attempt outcomes and candidate replay heartbeats."""

from alembic import op

revision = "0031_freshness_status"
down_revision = "0030_historical_pass_completion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE archive_import_runs
          ADD COLUMN last_attempt_at TIMESTAMPTZ,
          ADD COLUMN attempt_phase TEXT CHECK (attempt_phase IN ('awaiting_source','failed'));
        ALTER TABLE historical_replay_runs
          ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp();
        UPDATE historical_replay_runs SET updated_at=COALESCE(finished_at, started_at);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE historical_replay_runs DROP COLUMN updated_at;
        ALTER TABLE archive_import_runs DROP COLUMN last_attempt_at, DROP COLUMN attempt_phase;
    """)
