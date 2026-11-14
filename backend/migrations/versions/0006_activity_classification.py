"""Add SDE type classifications and complete daily activity signals."""
from alembic import op

revision = "0006_activity_classification"
down_revision = "0005_retention_observability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE TABLE eve_type_classifications (
      type_id INTEGER PRIMARY KEY,
      group_id INTEGER NOT NULL,
      category_id INTEGER NOT NULL,
      type_name TEXT NOT NULL,
      group_name TEXT NOT NULL,
      is_home_utility_signal BOOLEAN NOT NULL,
      is_pod BOOLEAN NOT NULL,
      is_ratting_ship BOOLEAN NOT NULL,
      structure_tier TEXT CHECK (
        structure_tier IS NULL OR structure_tier IN
          ('high_residency','medium_utility','low_poco_pos')
      ),
      source_version TEXT NOT NULL,
      imported_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    ALTER TABLE character_system_daily
      ADD COLUMN pod_losses INTEGER NOT NULL DEFAULT 0,
      ADD COLUMN ratting_losses INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE corp_system_daily
      ADD COLUMN pod_losses INTEGER NOT NULL DEFAULT 0,
      ADD COLUMN ratting_losses INTEGER NOT NULL DEFAULT 0;
    """)


def downgrade() -> None:
    op.execute("""
    ALTER TABLE corp_system_daily DROP COLUMN ratting_losses, DROP COLUMN pod_losses;
    ALTER TABLE character_system_daily DROP COLUMN ratting_losses, DROP COLUMN pod_losses;
    DROP TABLE eve_type_classifications;
    """)
