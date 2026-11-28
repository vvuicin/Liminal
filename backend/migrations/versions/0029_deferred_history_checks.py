"""Track the daily background historical correction attempt."""

from alembic import op

revision = "0029_deferred_history_checks"
down_revision = "0028_database_catchup_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""ALTER TABLE daily_reconciliation_state
               ADD COLUMN historical_checked_on DATE""")


def downgrade() -> None:
    op.execute("""ALTER TABLE daily_reconciliation_state
               DROP COLUMN historical_checked_on""")
