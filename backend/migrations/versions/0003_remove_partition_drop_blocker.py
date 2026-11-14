"""Remove a child foreign key that blocks raw partition retention."""
from alembic import op

revision = "0003_partition_fk"
down_revision = "0002_core_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE killmail_participants "
        "DROP CONSTRAINT IF EXISTS killmail_participants_killmail_id_occurred_at_fkey"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE killmail_participants ADD CONSTRAINT "
        "killmail_participants_killmail_id_occurred_at_fkey "
        "FOREIGN KEY (killmail_id,occurred_at) "
        "REFERENCES killmails(killmail_id,occurred_at)"
    )
