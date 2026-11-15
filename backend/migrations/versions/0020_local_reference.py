"""Store the complete local wormhole reference catalog and refresh status."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0020_local_reference"
down_revision = "0019_previous_history_ruleset"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "wormhole_regions",
        sa.Column("region_id", sa.Integer(), primary_key=True),
        sa.Column("region_name", sa.Text(), nullable=False),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )
    op.create_table(
        "wormhole_constellations",
        sa.Column("constellation_id", sa.Integer(), primary_key=True),
        sa.Column("region_id", sa.Integer(), sa.ForeignKey("wormhole_regions.region_id"), nullable=False),
        sa.Column("constellation_name", sa.Text(), nullable=False),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )
    op.create_table(
        "wormhole_class_definitions",
        sa.Column("class_code", sa.Text(), primary_key=True),
        sa.Column("wormhole_class_id", sa.Integer()),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("effect_power", sa.SmallInteger()),
        sa.Column("color", sa.Text()),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )
    op.create_table(
        "wormhole_celestial_types",
        sa.Column("type_id", sa.Integer(), primary_key=True),
        sa.Column("type_name", sa.Text(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("color", sa.Text()),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )
    op.create_table(
        "wormhole_system_reference",
        sa.Column("solar_system_id", sa.Integer(), sa.ForeignKey("wormhole_systems.solar_system_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("anoik_name", sa.Text(), nullable=False),
        sa.Column("class_code", sa.Text(), sa.ForeignKey("wormhole_class_definitions.class_code"), nullable=False),
        sa.Column("celestials", postgresql.JSONB(), nullable=False),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )
    op.create_table(
        "reference_refresh_state",
        sa.Column("source_name", sa.Text(), primary_key=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_success_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()),
        sa.Column("last_status", sa.Text(), nullable=False, server_default="never_checked"),
    )


def downgrade() -> None:
    op.drop_table("reference_refresh_state")
    op.drop_table("wormhole_system_reference")
    op.drop_table("wormhole_celestial_types")
    op.drop_table("wormhole_class_definitions")
    op.drop_table("wormhole_constellations")
    op.drop_table("wormhole_regions")
