"""Version history when CCP reference changes scoring inputs."""

import sqlalchemy as sa
from alembic import op

revision = "0021_ref_history_gen"
down_revision = "0020_local_reference"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reference_refresh_state",
        sa.Column("history_generation", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("reference_refresh_state", "history_generation")
