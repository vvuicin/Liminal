from dataclasses import dataclass

from app.history.models import (
    DepartureReason,
    HistoryObservation,
    HistoryStatus,
    ResidencyEpisode,
)


@dataclass(frozen=True)
class HistoryTransitionConfig:
    absence_days: int = 21
    maximum_uncovered_days: int = 21


DEFAULT_HISTORY_TRANSITION_CONFIG = HistoryTransitionConfig()


def apply_observation(
    episode: ResidencyEpisode | None,
    observation: HistoryObservation,
    *,
    config: HistoryTransitionConfig = DEFAULT_HISTORY_TRANSITION_CONFIG,
) -> ResidencyEpisode | None:
    if episode is None:
        if not observation.is_resident:
            return None
        return ResidencyEpisode(
            valid_from=observation.observed_at,
            last_observed_at=observation.observed_at,
            valid_to=None,
            status=HistoryStatus.CURRENT_RESIDENT,
        )
    if episode.status is not HistoryStatus.CURRENT_RESIDENT:
        return episode
    if observation.is_resident or observation.has_qualifying_activity:
        return ResidencyEpisode(
            valid_from=episode.valid_from,
            last_observed_at=observation.observed_at,
            valid_to=None,
            status=HistoryStatus.CURRENT_RESIDENT,
        )
    if not observation.everef_covered:
        uncovered_days = episode.uncovered_days + 1
        if uncovered_days > config.maximum_uncovered_days:
            return _close(episode, HistoryStatus.HISTORICAL_LAST_OBSERVED, DepartureReason.INSUFFICIENT_COVERAGE)
        return ResidencyEpisode(
            valid_from=episode.valid_from,
            last_observed_at=episode.last_observed_at,
            valid_to=None,
            status=HistoryStatus.CURRENT_RESIDENT,
            covered_inactive_days=episode.covered_inactive_days,
            uncovered_days=uncovered_days,
        )
    covered_inactive_days = episode.covered_inactive_days + 1
    if covered_inactive_days < config.absence_days:
        return ResidencyEpisode(
            valid_from=episode.valid_from,
            last_observed_at=episode.last_observed_at,
            valid_to=None,
            status=HistoryStatus.CURRENT_RESIDENT,
            covered_inactive_days=covered_inactive_days,
            uncovered_days=episode.uncovered_days,
        )
    if observation.eligible_eviction and observation.likely_evicted:
        return _close(episode, HistoryStatus.LIKELY_EVICTED, DepartureReason.ELIGIBLE_STRUCTURE_LOSS_AND_INACTIVITY)
    return _close(episode, HistoryStatus.LIKELY_MOVED_OUT, DepartureReason.NO_ACTIVITY_AFTER_COVERED_WINDOW)


def _close(
    episode: ResidencyEpisode,
    status: HistoryStatus,
    reason: DepartureReason,
) -> ResidencyEpisode:
    return ResidencyEpisode(
        valid_from=episode.valid_from,
        last_observed_at=episode.last_observed_at,
        valid_to=episode.last_observed_at,
        status=status,
        departure_reason=reason,
        covered_inactive_days=episode.covered_inactive_days,
        uncovered_days=episode.uncovered_days,
    )
