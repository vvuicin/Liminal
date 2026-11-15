"""Store zKillboard values separately from original killmail payloads."""

import sqlalchemy as sa
from alembic import op

revision = "0022_recent_kill_values"
down_revision = "0021_ref_history_gen"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("killmails", sa.Column("total_value_isk", sa.Numeric(), nullable=True))
    op.create_table(
        "recent_kill_value_checks",
        sa.Column(
            "solar_system_id", sa.Integer(),
            sa.ForeignKey("wormhole_systems.solar_system_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_status", sa.Text(), nullable=False),
        sa.Column("last_error", sa.Text()),
    )


def downgrade() -> None:
    op.drop_table("recent_kill_value_checks")
    op.drop_column("killmails", "total_value_isk")
