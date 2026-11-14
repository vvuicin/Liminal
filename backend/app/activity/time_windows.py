"""Explainable UTC activity-window inference from public combat timestamps."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

WINDOW_HOURS = 6
MINIMUM_OBSERVED_EVENTS = 3


@dataclass(frozen=True)
class ActivityWindow:
    """A representative six-hour UTC combat window, not a residency signal."""

    timezone: str
    start_hour_utc: int
    end_hour_utc: int
    observed_events: int


def infer_activity_window(hours_utc: Iterable[int]) -> ActivityWindow | None:
    """Find the busiest cyclic six-hour UTC period from observed combat events."""
    hours = tuple(hours_utc)
    if len(hours) < MINIMUM_OBSERVED_EVENTS:
        return None
    if any(hour < 0 or hour > 23 for hour in hours):
        raise ValueError("UTC hours must be within 0 through 23")
    counts = Counter(hours)
    start_hour = max(
        range(24),
        key=lambda start: (
            sum(counts[(start + offset) % 24] for offset in range(WINDOW_HOURS)),
            -start,
        ),
    )
    midpoint = (start_hour + WINDOW_HOURS // 2) % 24
    timezone = "USTZ" if midpoint < 8 else "AUTZ" if midpoint < 16 else "EUTZ"
    return ActivityWindow(
        timezone=timezone,
        start_hour_utc=start_hour,
        end_hour_utc=(start_hour + WINDOW_HOURS) % 24,
        observed_events=len(hours),
    )
