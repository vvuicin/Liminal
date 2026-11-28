"""Persist the difference between observed and applied historical source totals."""

from alembic import op

revision = "0033_historical_archive_queue"
down_revision = "0032_recent_archive_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE historical_archive_checks (
            day DATE PRIMARY KEY,
            observed_total INTEGER CHECK (observed_total >= 0),
            applied_total INTEGER CHECK (applied_total >= 0),
            observed_at TIMESTAMPTZ NOT NULL,
            checked_at TIMESTAMPTZ,
            pending_since TIMESTAMPTZ,
            next_attempt_at TIMESTAMPTZ,
            attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
            outcome TEXT CHECK (outcome IN ('verified','awaiting_source','failed'))
        );
        CREATE INDEX historical_archive_checks_due_idx
            ON historical_archive_checks(next_attempt_at, day) WHERE pending_since IS NOT NULL;
        ALTER TABLE daily_reconciliation_state
            ADD COLUMN historical_retry_at TIMESTAMPTZ,
            ADD COLUMN historical_started_at TIMESTAMPTZ,
            ADD COLUMN historical_updated_at TIMESTAMPTZ,
            ADD COLUMN historical_processed INTEGER NOT NULL DEFAULT 0,
            ADD COLUMN historical_cursor DATE,
            ADD COLUMN historical_scan_failed BOOLEAN NOT NULL DEFAULT FALSE;
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE daily_reconciliation_state
            DROP COLUMN historical_retry_at, DROP COLUMN historical_started_at,
            DROP COLUMN historical_updated_at, DROP COLUMN historical_processed,
            DROP COLUMN historical_cursor, DROP COLUMN historical_scan_failed;
        DROP TABLE historical_archive_checks;
    """)
