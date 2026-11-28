"""Remember derived history work across interrupted recent archive passes."""

from alembic import op

revision = "0032_recent_archive_progress"
down_revision = "0031_freshness_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE daily_reconciliation_state
          ADD COLUMN history_refresh_required BOOLEAN NOT NULL DEFAULT FALSE;
        WITH gap AS (
            SELECT min(a.day) AS day
            FROM archive_import_runs a CROSS JOIN daily_reconciliation_state s
            WHERE a.status <> 'completed'
              AND a.day BETWEEN s.completed_through - 6 AND s.completed_through
        )
        UPDATE daily_reconciliation_state
           SET completed_through=gap.day - 1, retry_required=TRUE
        FROM gap WHERE gap.day IS NOT NULL;
    """)


def downgrade() -> None:
    op.drop_column("daily_reconciliation_state", "history_refresh_required")
