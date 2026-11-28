"""Record worker attempts even when a child leaves a unit of work incomplete."""

from alembic import op

revision = "0037_ingestion_job_health"
down_revision = "0036_retire_empty_eviction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE ingestion_job_health (
          job_name TEXT PRIMARY KEY,
          phase TEXT NOT NULL CHECK(phase IN ('running','current','waiting','failed')),
          started_at TIMESTAMPTZ NOT NULL,
          finished_at TIMESTAMPTZ,
          last_success_at TIMESTAMPTZ,
          last_failure_kind TEXT,
          next_retry_at TIMESTAMPTZ
        );
    """)


def downgrade() -> None:
    op.drop_table("ingestion_job_health")
