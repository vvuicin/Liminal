"""Record user-accepted application updates for the resident updater agent."""

from alembic import op

revision = "0041_update_requests"
down_revision = "0040_potential_residency_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE update_requests (
            id BIGSERIAL PRIMARY KEY,
            approved_tag TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN
                ('queued','downloading','applying','completed','failed')),
            message TEXT,
            requested_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_update_requests_status ON update_requests (status);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS update_requests")