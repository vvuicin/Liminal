"""Record a completed first-run public intelligence snapshot."""
from alembic import op

revision = "0012_initial_intel_bootstrap"
down_revision = "0011_eviction_assessment_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE initial_intelligence_bootstrap (
             bootstrap_key TEXT PRIMARY KEY,
             lookback_days INTEGER NOT NULL CHECK (lookback_days > 0),
             completed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
           )"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE initial_intelligence_bootstrap")
