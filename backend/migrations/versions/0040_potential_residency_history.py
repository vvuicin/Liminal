"""Allow dated potential-residency episodes without asserting establishment."""
from alembic import op

revision = '0040_potential_residency_history'
down_revision = '0039_character_episodes'
branch_labels = None
depends_on = None

LEGACY_STATUSES = "'current_resident','former_resident','likely_moved_out','likely_evicted','historical_last_observed'"


def upgrade():
    op.execute(f"""ALTER TABLE residency_history DROP CONSTRAINT residency_history_status_check;
        ALTER TABLE residency_history ADD CONSTRAINT residency_history_status_check
        CHECK(status IN ({LEGACY_STATUSES},'potential_resident')) NOT VALID;
        ALTER TABLE residency_history VALIDATE CONSTRAINT residency_history_status_check;""")


def downgrade():
    # Never discard a user's newly preserved history as a side effect of downgrade.
    op.execute("""DO $$ BEGIN
        IF EXISTS(SELECT 1 FROM residency_history WHERE status='potential_resident') THEN
            RAISE EXCEPTION 'Cannot downgrade while potential residency history is retained';
        END IF;
        END $$;""")
    op.execute(f"""ALTER TABLE residency_history DROP CONSTRAINT residency_history_status_check;
        ALTER TABLE residency_history ADD CONSTRAINT residency_history_status_check
        CHECK(status IN ({LEGACY_STATUSES}));""")
