"""Treat every player Upwell structure as a home-capable Tier 1 loss."""

from alembic import op

revision = "0015_upwell_structure_tiers"
down_revision = "0014_tuning_source_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
    UPDATE eve_type_classifications SET structure_tier = CASE
      WHEN category_id = 65 AND group_name IN ('Citadel','Engineering Complex','Refinery')
        THEN 'high_residency'
      WHEN category_id = 23 AND group_name = 'Control Tower'
        THEN 'medium_utility'
      WHEN structure_tier IN ('high_residency','medium_utility') THEN NULL
      ELSE structure_tier END
    WHERE structure_tier IS DISTINCT FROM CASE
      WHEN category_id = 65 AND group_name IN ('Citadel','Engineering Complex','Refinery')
        THEN 'high_residency'
      WHEN category_id = 23 AND group_name = 'Control Tower'
        THEN 'medium_utility'
      WHEN structure_tier IN ('high_residency','medium_utility') THEN NULL
      ELSE structure_tier END;
    WITH changed AS (
      UPDATE structure_loss_events AS loss SET
        structure_tier = classification.structure_tier
      FROM eve_type_classifications AS classification
      WHERE loss.structure_type_id = classification.type_id
        AND classification.structure_tier IS NOT NULL
        AND loss.structure_tier IS DISTINCT FROM classification.structure_tier
      RETURNING loss.occurred_at::date AS day
    )
    INSERT INTO source_fact_revisions(day,kind)
      SELECT DISTINCT day,'classification' FROM changed
    ON CONFLICT(day,kind) DO UPDATE SET
      revision=nextval('source_fact_revision_seq'),changed_at=clock_timestamp();
    """)


def downgrade() -> None:
    # Classification is corrected source metadata; restoring the former
    # name-based classification would reintroduce incorrect evidence.
    pass
