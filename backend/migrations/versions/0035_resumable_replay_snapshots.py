"""Store replay schedules and the mutable boundary at verified checkpoints."""

from alembic import op

revision = "0035_resumable_replay_snapshots"
down_revision = "0034_live_sequence_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE historical_replay_runs ADD COLUMN checkpoint_days DATE[];
        ALTER TABLE historical_replay_runs ADD COLUMN pause_reason TEXT;
        CREATE TABLE historical_replay_checkpoints (
            ruleset_id TEXT NOT NULL REFERENCES historical_replay_runs ON DELETE CASCADE,
            day DATE NOT NULL,
            open_history JSONB NOT NULL,
            boundary_state JSONB NOT NULL,
            PRIMARY KEY(ruleset_id, day)
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE historical_replay_checkpoints;
        ALTER TABLE historical_replay_runs DROP COLUMN pause_reason, DROP COLUMN checkpoint_days;
    """)
