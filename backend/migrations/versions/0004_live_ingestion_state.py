"""Persist live-feed position and archive catch-up completion."""
from alembic import op

revision = "0004_live_ingestion_state"
down_revision = "0003_partition_fk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE ingestion_cursors (
      source_name TEXT PRIMARY KEY,
      last_sequence BIGINT NOT NULL,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE archive_import_runs (
      day DATE PRIMARY KEY,
      source_url TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('completed','failed')),
      completed_at TIMESTAMPTZ,
      error TEXT
    );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE archive_import_runs; DROP TABLE ingestion_cursors;")
