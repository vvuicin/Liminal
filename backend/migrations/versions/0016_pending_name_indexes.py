"""Support frequent, prioritized bulk name lookups during history import."""

from alembic import op

revision = "0016_pending_name_indexes"
down_revision = "0015_upwell_structure_tiers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    CREATE INDEX ix_pending_corporation_names
      ON corporations(corporation_id) WHERE resolution_status='pending';
    CREATE INDEX ix_pending_alliance_names
      ON alliances(alliance_id) WHERE resolution_status='pending';
    CREATE INDEX ix_pending_character_names
      ON characters(character_id) WHERE resolution_status='pending';
    """)


def downgrade() -> None:
    op.execute("""
    DROP INDEX ix_pending_character_names;
    DROP INDEX ix_pending_alliance_names;
    DROP INDEX ix_pending_corporation_names;
    """)
