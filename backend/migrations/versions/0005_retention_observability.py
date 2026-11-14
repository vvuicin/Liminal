"""Add bounded operational counters and current metric snapshots."""
from alembic import op

revision = "0005_retention_observability"
down_revision = "0004_live_ingestion_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE ingestion_source_stats (
      source_name TEXT PRIMARY KEY,
      seen_count BIGINT NOT NULL DEFAULT 0,
      accepted_count BIGINT NOT NULL DEFAULT 0,
      deduplicated_count BIGINT NOT NULL DEFAULT 0,
      rejected_count BIGINT NOT NULL DEFAULT 0,
      last_event_at TIMESTAMPTZ,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE operational_metrics (
      metric_name TEXT PRIMARY KEY,
      value JSONB NOT NULL,
      observed_at TIMESTAMPTZ NOT NULL
    );
    CREATE TABLE maintenance_runs (
      run_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
      started_at TIMESTAMPTZ NOT NULL,
      completed_at TIMESTAMPTZ,
      status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
      raw_json_pruned BIGINT NOT NULL DEFAULT 0,
      dropped_partitions TEXT[] NOT NULL DEFAULT '{}',
      error TEXT
    );
    """)


def downgrade() -> None:
    op.execute(
        "DROP TABLE maintenance_runs; "
        "DROP TABLE operational_metrics; "
        "DROP TABLE ingestion_source_stats;"
    )
