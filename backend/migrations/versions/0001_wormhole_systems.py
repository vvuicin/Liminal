"""Create the permanent J-space metadata domain."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001_wormhole_systems"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wormhole_systems",
        sa.Column("solar_system_id", sa.Integer(), primary_key=True),
        sa.Column("j_name", sa.Text(), nullable=False),
        sa.Column("region_id", sa.Integer(), nullable=False),
        sa.Column("wormhole_class", sa.SmallInteger()),
        sa.Column("effect", sa.Text()),
        sa.Column("statics", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("is_shattered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("can_anchor_structures", sa.Boolean(), nullable=False),
        sa.Column("has_npc_stations", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("residency_inference_allowed", sa.Boolean(), nullable=False),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("source_version", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint("region_id BETWEEN 11000001 AND 11000033", name="wormhole_systems_jspace_region"),
    )
    op.create_index("ix_wormhole_systems_j_name", "wormhole_systems", ["j_name"])


def downgrade() -> None:
    op.drop_index("ix_wormhole_systems_j_name", table_name="wormhole_systems")
    op.drop_table("wormhole_systems")
