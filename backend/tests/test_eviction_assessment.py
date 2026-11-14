from datetime import UTC, datetime, timedelta

from app.evictions.assessment import (
    ActivityWindow,
    EvictionStatus,
    assess_eviction,
)

LOSS = datetime(2026, 10, 1, tzinfo=UTC)
BASELINE = ActivityWindow(60, 55, 12, 6, 18, 8)


def test_one_loss_never_means_eviction_in_immediate_window() -> None:
    result = assess_eviction(
        first_loss_at=LOSS, as_of=LOSS + timedelta(days=3),
        affected_corporation_id=2000001, pre_loss=BASELINE,
        post_loss=ActivityWindow(3, 3, 0, 0, 0, 0),
    )
    assert result.status is EvictionStatus.STRUCTURE_LOST


def test_continued_post_loss_activity_remains_potentially_evicted() -> None:
    result = assess_eviction(
        first_loss_at=LOSS, as_of=LOSS + timedelta(days=31),
        affected_corporation_id=2000001, pre_loss=BASELINE,
        post_loss=ActivityWindow(30, 28, 1, 1, 1, 0),
    )
    assert result.status is EvictionStatus.POSSIBLE_EVICTION


def test_zero_post_loss_activity_for_21_days_becomes_evicted() -> None:
    result = assess_eviction(
        first_loss_at=LOSS, as_of=LOSS + timedelta(days=21),
        affected_corporation_id=2000001, pre_loss=BASELINE,
        post_loss=ActivityWindow(21, 20, 0, 0, 0, 0),
    )
    assert result.status is EvictionStatus.LIKELY_EVICTED


def test_recovered_activity_is_residency_maintained() -> None:
    result = assess_eviction(
        first_loss_at=LOSS, as_of=LOSS + timedelta(days=20),
        affected_corporation_id=2000001, pre_loss=BASELINE,
        post_loss=ActivityWindow(20, 19, 6, 4, 9, 3),
    )
    assert result.status is EvictionStatus.RESIDENCY_MAINTAINED


def test_poor_coverage_is_uncertain_after_short_term_window() -> None:
    result = assess_eviction(
        first_loss_at=LOSS, as_of=LOSS + timedelta(days=20),
        affected_corporation_id=2000001, pre_loss=BASELINE,
        post_loss=ActivityWindow(20, 3, 0, 0, 0, 0),
    )
    assert result.status is EvictionStatus.UNCERTAIN
