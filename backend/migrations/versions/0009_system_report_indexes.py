"""Index precomputed System Intelligence report lookup paths."""
from alembic import op

revision = "0009_system_report_indexes"
down_revision = "0008_celestial_layout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE INDEX ix_corp_residency_scores_system_config_rank
           ON corp_residency_scores
           (solar_system_id,config_version,score DESC,corporation_id)"""
    )
    op.execute(
        """CREATE INDEX ix_residency_history_system_entity_period
           ON residency_history
           (solar_system_id,entity_type,valid_from DESC)"""
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_residency_history_system_entity_period")
    op.execute("DROP INDEX ix_corp_residency_scores_system_config_rank")
