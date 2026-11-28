"""Record completed background correction passes for replay scheduling."""

from alembic import op

revision = "0030_historical_pass_completion"
down_revision = "0029_deferred_history_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""ALTER TABLE daily_reconciliation_state
               ADD COLUMN historical_finished_on DATE""")


def downgrade() -> None:
    op.execute("""ALTER TABLE daily_reconciliation_state
               DROP COLUMN historical_finished_on""")
