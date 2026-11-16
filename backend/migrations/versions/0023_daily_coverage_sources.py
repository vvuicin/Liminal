"""Track reconciled zKillboard days separately from EVE Ref archives."""

from alembic import op

revision = "0023_daily_coverage_sources"
down_revision = "0022_recent_kill_values"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE archive_import_runs
          ADD COLUMN coverage_source TEXT NOT NULL DEFAULT 'everef'
            CHECK (coverage_source IN ('everef','zkill_history')),
          ADD COLUMN source_total INTEGER CHECK (source_total >= 0),
          ADD COLUMN index_digest TEXT,
          ADD COLUMN checked_at TIMESTAMPTZ;
        ALTER TABLE data_coverage_daily
          ADD COLUMN zkill_reconciled BOOLEAN NOT NULL DEFAULT FALSE;
        UPDATE data_coverage_daily AS coverage SET everef_imported=FALSE
          WHERE everef_imported AND NOT EXISTS (SELECT 1 FROM archive_import_runs AS runs
            WHERE runs.day=coverage.day AND runs.status='completed' AND runs.coverage_source='everef');
        CREATE TABLE daily_reconciliation_state (
          singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
          completed_through DATE,
          last_success_at TIMESTAMPTZ,
          retry_required BOOLEAN NOT NULL DEFAULT FALSE,
          source_totals JSONB NOT NULL DEFAULT '{}'
        );
        INSERT INTO daily_reconciliation_state(singleton) VALUES (TRUE);
    """)


def downgrade():
    op.execute("""
        DROP TABLE daily_reconciliation_state;
        ALTER TABLE data_coverage_daily DROP COLUMN zkill_reconciled;
        ALTER TABLE archive_import_runs DROP COLUMN checked_at,
          DROP COLUMN index_digest, DROP COLUMN source_total, DROP COLUMN coverage_source;
    """)
