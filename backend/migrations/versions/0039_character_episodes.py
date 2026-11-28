"""Preserve independently versioned character episode boundary state."""
from alembic import op

revision = "0039_character_episodes"
down_revision = "0038_foundation_progress"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE character_residency_boundary
      (LIKE residency_boundary_state INCLUDING ALL);
      ALTER TABLE historical_replay_checkpoints ADD COLUMN character_boundary_state jsonb NOT NULL DEFAULT '[]';""")


def downgrade():
    op.execute("""ALTER TABLE historical_replay_checkpoints DROP COLUMN character_boundary_state;
      DROP TABLE character_residency_boundary;""")
