"""Persist explainable resident correlations for public structure losses."""

from alembic import op

revision = "0010_structure_loss_correlations"
down_revision = "0009_system_report_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # This is derived, permanent intelligence attached only to the permanent
    # distilled structure-loss fact.  It deliberately has no FK to killmails.
    op.execute(
        """
        CREATE TABLE structure_loss_correlations (
          killmail_id BIGINT PRIMARY KEY
            REFERENCES structure_loss_events(killmail_id) ON DELETE CASCADE,
          affected_corporation_id BIGINT,
          correlation_kind TEXT NOT NULL CHECK (correlation_kind IN (
            'direct_resident_owner', 'same_alliance_resident',
            'co_defender_resident', 'unmatched', 'not_assessable'
          )),
          eligible_for_assessment BOOLEAN NOT NULL,
          rationale JSONB NOT NULL,
          computed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX ix_structure_loss_correlations_affected_corporation
          ON structure_loss_correlations(affected_corporation_id)
          WHERE affected_corporation_id IS NOT NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE structure_loss_correlations")
