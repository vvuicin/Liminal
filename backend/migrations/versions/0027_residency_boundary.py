"""Retain source-validated chronological support at the rolling boundary."""
from alembic import op

revision = "0027_residency_boundary"
down_revision = "0026_character_name_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE residency_boundary_state (
      ruleset_id text NOT NULL,
      solar_system_id integer NOT NULL,
      config_fingerprint text NOT NULL,
      evaluated_at date NOT NULL,
      dependency_start date NOT NULL,
      source_revision bigint NOT NULL,
      support jsonb NOT NULL,
      PRIMARY KEY(ruleset_id,solar_system_id),
      CHECK(dependency_start <= evaluated_at)
    )""")


def downgrade() -> None:
    op.execute("DROP TABLE residency_boundary_state")
