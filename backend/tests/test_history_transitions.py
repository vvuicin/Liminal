from datetime import date, timedelta

from app.history.models import DepartureReason, HistoryObservation, HistoryStatus
from app.history.transitions import HistoryTransitionConfig, apply_observation


START = date(2026, 1, 1)


def resident_observation(day: date) -> HistoryObservation:
    return HistoryObservation(
        observed_at=day,
        is_resident=True,
        has_qualifying_activity=True,
        everef_covered=True,
    )


def inactive_observation(day: date, *, covered: bool = True, likely_evicted: bool = False) -> HistoryObservation:
    return HistoryObservation(
        observed_at=day,
        is_resident=False,
        has_qualifying_activity=False,
        everef_covered=covered,
        eligible_eviction=likely_evicted,
        likely_evicted=likely_evicted,
    )


def test_resident_observation_opens_and_continues_current_episode() -> None:
    episode = apply_observation(None, resident_observation(START))

    assert episode.status is HistoryStatus.CURRENT_RESIDENT
    assert episode.valid_from == START
    assert episode.last_observed_at == START

    continued = apply_observation(episode, resident_observation(START + timedelta(days=7)))

    assert continued.status is HistoryStatus.CURRENT_RESIDENT
    assert continued.valid_from == START
    assert continued.last_observed_at == START + timedelta(days=7)


def test_21_everef_covered_inactive_days_close_episode_as_likely_moved_out() -> None:
    episode = apply_observation(None, resident_observation(START))
    for offset in range(1, 22):
        episode = apply_observation(episode, inactive_observation(START + timedelta(days=offset)))

    assert episode.status is HistoryStatus.LIKELY_MOVED_OUT
    assert episode.departure_reason is DepartureReason.NO_ACTIVITY_AFTER_COVERED_WINDOW
    assert episode.valid_to == START


def test_r2z2_only_inactive_day_does_not_advance_departure_window() -> None:
    episode = apply_observation(None, resident_observation(START))
    episode = apply_observation(episode, inactive_observation(START + timedelta(days=1), covered=False))
    for offset in range(2, 22):
        episode = apply_observation(episode, inactive_observation(START + timedelta(days=offset)))

    assert episode.status is HistoryStatus.CURRENT_RESIDENT
    assert episode.covered_inactive_days == 20


def test_inadequate_coverage_marks_historical_last_observed_when_window_expires() -> None:
    episode = apply_observation(None, resident_observation(START))
    config = HistoryTransitionConfig(absence_days=3, maximum_uncovered_days=1)
    episode = apply_observation(episode, inactive_observation(START + timedelta(days=1), covered=False), config=config)
    episode = apply_observation(episode, inactive_observation(START + timedelta(days=2), covered=False), config=config)

    assert episode.status is HistoryStatus.HISTORICAL_LAST_OBSERVED
    assert episode.departure_reason is DepartureReason.INSUFFICIENT_COVERAGE
    assert episode.valid_to == START


def test_eligible_likely_eviction_after_covered_window_closes_as_likely_evicted() -> None:
    episode = apply_observation(None, resident_observation(START))
    for offset in range(1, 22):
        episode = apply_observation(
            episode,
            inactive_observation(START + timedelta(days=offset), likely_evicted=True),
        )

    assert episode.status is HistoryStatus.LIKELY_EVICTED
    assert episode.departure_reason is DepartureReason.ELIGIBLE_STRUCTURE_LOSS_AND_INACTIVITY
