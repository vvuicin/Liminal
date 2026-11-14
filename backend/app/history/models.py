from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class HistoryStatus(StrEnum):
    CURRENT_RESIDENT = "current_resident"
    LIKELY_MOVED_OUT = "likely_moved_out"
    LIKELY_EVICTED = "likely_evicted"
    HISTORICAL_LAST_OBSERVED = "historical_last_observed"


class DepartureReason(StrEnum):
    NO_ACTIVITY_AFTER_COVERED_WINDOW = "no_activity_after_covered_window"
    ELIGIBLE_STRUCTURE_LOSS_AND_INACTIVITY = "eligible_structure_loss_and_inactivity"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"


@dataclass(frozen=True)
class HistoryObservation:
    observed_at: date
    is_resident: bool
    has_qualifying_activity: bool
    everef_covered: bool
    eligible_eviction: bool = False
    likely_evicted: bool = False


@dataclass(frozen=True)
class ResidencyEpisode:
    valid_from: date
    last_observed_at: date
    valid_to: date | None
    status: HistoryStatus
    departure_reason: DepartureReason | None = None
    covered_inactive_days: int = 0
    uncovered_days: int = 0
