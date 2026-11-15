"""Checkpoint candidate rebuilds and record their source snapshot."""

from alembic import op

revision = "0018_history_replay_runs"
down_revision = "0017_versioned_replay_projection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE active_history_ruleset
      ADD COLUMN automation_paused BOOLEAN NOT NULL DEFAULT false;
    CREATE TABLE historical_replay_runs (
      ruleset_id TEXT PRIMARY KEY,
      selected_days DATE[] NOT NULL,
      source_revision BIGINT NOT NULL,
      checkpoint_index INTEGER NOT NULL DEFAULT -1,
      status TEXT NOT NULL CHECK (status IN ('running','failed','ready','promoted')),
      failure_summary TEXT,
      started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
      finished_at TIMESTAMPTZ,
      CHECK (cardinality(selected_days) > 0)
    );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE historical_replay_runs; ALTER TABLE active_history_ruleset DROP COLUMN automation_paused")
