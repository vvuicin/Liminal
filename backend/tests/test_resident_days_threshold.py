"""Shipped Resident establishment threshold, independent of historical fixtures."""
from datetime import date, timedelta

import pytest

from app.residency.episodes import DEFAULT_EPISODE_CONFIG, HomeLoss, evaluate_system
from app.residency.scoring import CorporationDailyActivity, SystemEligibility

START = date(2026, 1, 1)
TEN_DAYS = [0, 2, 7, 9, 14, 16, 21, 23, 28, 35]


def assess_default(offsets, end=None, *, pilots=(1,), losses=()):
    end = max(offsets, default=0) if end is None else end
    return evaluate_system(
        activities=[CorporationDailyActivity(2100001, 31000001, START + timedelta(days=n),
                    kills=1, encounters=1, active_pilot_ids=pilots) for n in offsets],
        losses=losses, combats=(), eligibility=SystemEligibility(31000001, True, True, False),
        covered_dates={START + timedelta(days=n) for n in range(end + 1)},
        as_of=START + timedelta(days=end), config=DEFAULT_EPISODE_CONFIG,
    )[2100001]


def test_shipped_thresholds_require_ten_resident_days_and_five_potential_days():
    assert DEFAULT_EPISODE_CONFIG.resident_days == 10
    assert DEFAULT_EPISODE_CONFIG.potential_days == 5
    assert assess_default([0, 1, 7, 8, 14]).status == "potential_resident"


@pytest.mark.parametrize("offsets", [[0, 7, 14, 21, 28, 35], TEN_DAYS[:-1]])
def test_six_or_nine_days_cannot_establish_residency(offsets):
    result = assess_default(offsets)
    assert result.status == "potential_resident"
    assert result.episodes == []


@pytest.mark.parametrize("pilots", [(1,), tuple(range(100))])
def test_ten_days_establish_residency_regardless_of_pilot_count(pilots):
    assert assess_default(TEN_DAYS, pilots=pilots).status == "resident"


@pytest.mark.parametrize("offsets", [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 28],  # Three ISO weeks, sufficient span.
    [0, 1, 2, 7, 8, 9, 14, 15, 16, 27],  # Four ISO weeks, only 27 elapsed days.
    [0, 1, 7, 8, 14, 15, 21, 22, 28, 85],  # One day in the recent 30-day window.
])
def test_ten_days_still_require_weeks_span_and_recent_persistence(offsets):
    assert assess_default(offsets).status == "potential_resident"


def test_established_resident_can_return_without_repeating_ten_days():
    result = assess_default(TEN_DAYS + [220, 226])
    assert result.status == "resident"
    assert len(result.episodes) == 2
    assert result.episodes[0].status == "likely_moved_out"
    assert assess_default([220, 226]).status == "unclassified"


def test_quiet_holder_keeps_structure_supported_residency():
    losses = [HomeLoss(n, START + timedelta(days=day), 2100001, "high_residency", (2100002,))
              for n, day in [(1, 40), (2, 41)]]
    assert assess_default([], 50, losses=losses).status == "resident"
