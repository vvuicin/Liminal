"""Cache public corporation profile fields independently of residency."""

from alembic import op

revision = "0024_corporation_profiles"
down_revision = "0023_daily_coverage_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE EXTENSION IF NOT EXISTS pg_trgm;
        CREATE TABLE corporation_public_profiles (
            corporation_id BIGINT PRIMARY KEY REFERENCES corporations(corporation_id),
            ticker TEXT,
            date_founded TIMESTAMPTZ,
            ceo_id BIGINT,
            member_count INTEGER CHECK (member_count >= 0),
            fetched_at TIMESTAMPTZ,
            expires_at TIMESTAMPTZ NOT NULL,
            etag TEXT,
            retry_after_at TIMESTAMPTZ,
            last_error TEXT
        );
        CREATE INDEX corporation_name_trgm_idx ON corporations
          USING gin (lower(name) gin_trgm_ops) WHERE name IS NOT NULL;
        CREATE INDEX corporation_ticker_lookup_idx ON corporation_public_profiles
          (lower(ticker)) WHERE ticker IS NOT NULL;
        CREATE INDEX structure_loss_owner_recent_idx ON structure_loss_events
          (owner_corporation_id, occurred_at DESC)
          WHERE owner_corporation_id IS NOT NULL;
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX structure_loss_owner_recent_idx;
        DROP INDEX corporation_ticker_lookup_idx;
        DROP INDEX corporation_name_trgm_idx;
        DROP TABLE corporation_public_profiles;
    """)
