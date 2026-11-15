"""Remember one rollback generation while older derived projections retire."""

from alembic import op

revision = "0019_previous_history_ruleset"
down_revision = "0018_history_replay_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    ALTER TABLE active_history_ruleset ADD COLUMN previous_ruleset_id TEXT;
    UPDATE active_history_ruleset SET previous_ruleset_id='legacy'
      WHERE ruleset_id<>'legacy'
        AND EXISTS(SELECT 1 FROM residency_history WHERE ruleset_id='legacy');
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE active_history_ruleset DROP COLUMN previous_ruleset_id")
