"""Include stations and asteroid belts in permanent system layout."""

from alembic import op

revision = "0008_celestial_layout"
down_revision = "0007_wormhole_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("wormhole_celestials_kind", "wormhole_celestials", type_="check")
    op.create_check_constraint(
        "wormhole_celestials_kind",
        "wormhole_celestials",
        "kind IN ('star','planet','moon','asteroid_belt','npc_station')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM wormhole_celestials WHERE kind IN ('asteroid_belt','npc_station')")
    op.drop_constraint("wormhole_celestials_kind", "wormhole_celestials", type_="check")
    op.create_check_constraint(
        "wormhole_celestials_kind",
        "wormhole_celestials",
        "kind IN ('star','planet','moon')",
    )
