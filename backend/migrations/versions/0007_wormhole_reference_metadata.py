"""Add normalized permanent wormhole reference metadata."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_wormhole_reference"
down_revision = "0006_activity_classification"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reference_imports",
        sa.Column("reference_import_id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("source_name", sa.Text(), nullable=False),
        sa.Column("source_version", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("payload_sha256", sa.Text(), nullable=False),
        sa.Column("http_etag", sa.Text()),
        sa.Column("http_last_modified", sa.Text()),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("record_counts", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.UniqueConstraint("source_name", "source_version", "payload_sha256", name="uq_reference_import_identity"),
    )

    op.add_column("wormhole_systems", sa.Column("constellation_id", sa.Integer()))
    op.add_column("wormhole_systems", sa.Column("star_id", sa.BigInteger()))
    op.add_column("wormhole_systems", sa.Column("position_x", sa.Double()))
    op.add_column("wormhole_systems", sa.Column("position_y", sa.Double()))
    op.add_column("wormhole_systems", sa.Column("position_z", sa.Double()))
    op.add_column("wormhole_systems", sa.Column("radius", sa.Double()))
    op.add_column("wormhole_systems", sa.Column("security_status", sa.Double()))
    op.add_column("wormhole_systems", sa.Column("effect_type_id", sa.Integer()))
    op.add_column("wormhole_systems", sa.Column("ccp_reference_import_id", sa.BigInteger()))
    op.add_column("wormhole_systems", sa.Column("supplemental_reference_import_id", sa.BigInteger()))
    op.create_foreign_key(
        "fk_wormhole_systems_ccp_reference",
        "wormhole_systems",
        "reference_imports",
        ["ccp_reference_import_id"],
        ["reference_import_id"],
    )
    op.create_foreign_key(
        "fk_wormhole_systems_supplemental_reference",
        "wormhole_systems",
        "reference_imports",
        ["supplemental_reference_import_id"],
        ["reference_import_id"],
    )

    op.create_table(
        "wormhole_celestials",
        sa.Column("celestial_id", sa.BigInteger(), primary_key=True),
        sa.Column("solar_system_id", sa.Integer(), sa.ForeignKey("wormhole_systems.solar_system_id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("type_id", sa.Integer(), nullable=False),
        sa.Column("type_name", sa.Text()),
        sa.Column("orbit_id", sa.BigInteger()),
        sa.Column("celestial_index", sa.SmallInteger()),
        sa.Column("orbit_index", sa.SmallInteger()),
        sa.Column("position_x", sa.Double()),
        sa.Column("position_y", sa.Double()),
        sa.Column("position_z", sa.Double()),
        sa.Column("radius", sa.Double()),
        sa.Column("attributes", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("statistics", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
        sa.CheckConstraint("kind IN ('star','planet','moon')", name="wormhole_celestials_kind"),
    )
    op.create_index("ix_wormhole_celestials_system", "wormhole_celestials", ["solar_system_id", "kind"])

    op.create_table(
        "wormhole_types",
        sa.Column("wormhole_code", sa.Text(), primary_key=True),
        sa.Column("type_id", sa.Integer()),
        sa.Column("destination_class", sa.Text()),
        sa.Column("source_classes", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("is_static", sa.Boolean()),
        sa.Column("lifetime_hours", sa.Double()),
        sa.Column("max_mass_per_jump_kg", sa.BigInteger()),
        sa.Column("total_mass_kg", sa.BigInteger()),
        sa.Column("mass_regeneration_kg", sa.BigInteger()),
        sa.Column("sibling_groups", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )

    op.create_table(
        "wormhole_system_statics",
        sa.Column("solar_system_id", sa.Integer(), sa.ForeignKey("wormhole_systems.solar_system_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("wormhole_code", sa.Text(), sa.ForeignKey("wormhole_types.wormhole_code"), primary_key=True),
        sa.Column("ordinal", sa.SmallInteger(), nullable=False),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
        sa.UniqueConstraint("solar_system_id", "ordinal", name="uq_wormhole_system_static_ordinal"),
    )

    op.create_table(
        "wormhole_effects",
        sa.Column("effect_name", sa.Text(), primary_key=True),
        sa.Column("modifiers_by_class", postgresql.JSONB(), nullable=False),
        sa.Column("reference_import_id", sa.BigInteger(), sa.ForeignKey("reference_imports.reference_import_id"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("wormhole_effects")
    op.drop_table("wormhole_system_statics")
    op.drop_table("wormhole_types")
    op.drop_index("ix_wormhole_celestials_system", table_name="wormhole_celestials")
    op.drop_table("wormhole_celestials")
    op.drop_constraint("fk_wormhole_systems_supplemental_reference", "wormhole_systems", type_="foreignkey")
    op.drop_constraint("fk_wormhole_systems_ccp_reference", "wormhole_systems", type_="foreignkey")
    for column in (
        "supplemental_reference_import_id",
        "ccp_reference_import_id",
        "effect_type_id",
        "security_status",
        "radius",
        "position_z",
        "position_y",
        "position_x",
        "star_id",
        "constellation_id",
    ):
        op.drop_column("wormhole_systems", column)
    op.drop_table("reference_imports")
