"""Index case-insensitive public character name prefixes."""

from alembic import op

revision = "0026_character_name_search"
down_revision = "0025_shattered_residency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE INDEX ix_characters_name_prefix ON characters
                  (lower(name) text_pattern_ops) WHERE name IS NOT NULL""")


def downgrade() -> None:
    op.execute("DROP INDEX ix_characters_name_prefix")
