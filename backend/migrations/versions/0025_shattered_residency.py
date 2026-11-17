"""Allow activity-based residency in shattered J-space systems."""

from alembic import op

revision = "0025_shattered_residency"
down_revision = "0024_corporation_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE wormhole_systems
        SET residency_inference_allowed = true
        WHERE is_shattered AND NOT residency_inference_allowed
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE wormhole_systems
        SET residency_inference_allowed = false
        WHERE is_shattered
    """)
