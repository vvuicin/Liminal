"""Track changed public source days while historical rules are tuned."""
from alembic import op


revision = "0014_tuning_source_revisions"
down_revision = "0013_historical_residency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE SEQUENCE source_fact_revision_seq;
    CREATE TABLE source_fact_revisions (
      day DATE NOT NULL,
      kind TEXT NOT NULL,
      revision BIGINT NOT NULL DEFAULT nextval('source_fact_revision_seq'),
      changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY (day,kind)
    );
    CREATE INDEX source_fact_revisions_revision_idx ON source_fact_revisions(revision);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE source_fact_revisions; DROP SEQUENCE source_fact_revision_seq;")
