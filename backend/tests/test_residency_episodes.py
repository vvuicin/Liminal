"""Behavioral contracts for the approved chronological residency rules."""
from dataclasses import replace
from datetime import date, timedelta

from app.residency.episodes import (
    DEFAULT_EPISODE_CONFIG,
    Combat,
    HomeLoss,
    evaluate_system,
)
from app.residency.scoring import CorporationDailyActivity, SystemEligibility

SYSTEM = 31000001
CORP = 2100001
OTHER = 2100002
START = date(2026, 1, 1)
ELIGIBILITY = SystemEligibility(SYSTEM, True, True, False)


def activities(offsets, corp=CORP, pilots=(1,)):
    return [CorporationDailyActivity(corp, SYSTEM, START + timedelta(days=d),
            kills=1, encounters=1, active_pilot_ids=pilots) for d in offsets]


def assess(rows, day, losses=(), combats=(), covered=None, eligibility=ELIGIBILITY, config=DEFAULT_EPISODE_CONFIG):
    return evaluate_system(activities=rows, losses=losses, combats=combats,
        covered_dates=covered if covered is not None else {START + timedelta(days=d) for d in range(day + 1)},
        eligibility=eligibility, as_of=START + timedelta(days=day), config=config)


def test_one_persistent_pilot_and_large_fleet_get_identical_labels():
    for pilots in [(1,), tuple(range(100))]:
        assert assess(activities([0, 7, 14, 21, 28, 35], pilots=pilots), 35)[CORP].status == "resident"
    assert assess(activities(range(7), pilots=tuple(range(100))), 6)[CORP].status == "unclassified"


def test_potential_requires_distinct_weeks_and_elapsed_persistence():
    assert assess(activities([0, 7, 14]), 14)[CORP].status == "potential_resident"


def test_departure_uses_evidence_dates_not_recalculation_or_isolated_visit():
    rows = activities([0, 7, 14, 21, 28, 35, 85])
    result = assess(rows, 130)[CORP]
    assert result.status == "likely_moved_out"
    assert result.episodes[0].last_supported == START + timedelta(days=35)


def test_departure_and_return_preserve_both_episodes_without_future_leakage():
    rows = activities([0, 7, 14, 21, 28, 35, 220, 227, 234, 241, 248, 255])
    assert assess(rows, 200)[CORP].status == "likely_moved_out"
    result = assess(rows, 255)[CORP]
    assert result.status == "resident"
    assert len(result.episodes) == 2
    assert result.episodes[0].status == "likely_moved_out"


def test_missing_archives_cannot_close_an_episode():
    rows = activities([0, 7, 14, 21, 28, 35])
    result = assess(rows, 180, covered={START + timedelta(days=d) for d in range(36)})[CORP]
    assert result.status == "potential_resident"
    assert result.evidence["departure_coverage_sufficient"] is False


def test_structures_do_not_count_as_pilot_activity():
    rows = activities([0, 7, 14, 21, 28, 35])
    rows += [CorporationDailyActivity(CORP, SYSTEM, START + timedelta(days=170), losses=10, structure_losses=10)]
    assert assess(rows, 180)[CORP].status == "likely_moved_out"


def test_recent_holding_home_losses_assess_each_associated_resident():
    rows = activities([0, 7, 14, 21, 28, 35]) + activities([0, 7, 14, 21, 28, 35], OTHER)
    losses = [HomeLoss(100, START + timedelta(days=45), 2100003, "high_residency", (2100004,)),
              HomeLoss(101, START + timedelta(days=46), 2100003, "high_residency", (2100004,))]
    result = assess(rows, 50, losses)
    assert result[2100003].status == "resident"
    for corp in [CORP, OTHER, 2100003]:
        assert result[corp].eviction_status == "possible_eviction"
    rows += activities([60, 67, 74, 81, 88, 95, 102, 109, 116, 123, 130, 137], CORP)
    result = assess(rows, 150, losses)
    assert result[CORP].status == "resident"
    assert result[OTHER].status == "likely_evicted"
    assert result[2100003].status == "likely_evicted"


def test_previous_residency_plus_defense_and_associated_loss_renews_residency():
    rows = activities([0, 7, 14, 21, 28, 35, 220]) + activities([190, 197, 204, 211, 218, 225], OTHER)
    loss = HomeLoss(1, START + timedelta(days=225), OTHER, "high_residency", (2100004,))
    combat = Combat(2, START + timedelta(days=220), CORP, (2100004,))
    result = assess(rows, 230, [loss], [combat])[CORP]
    assert result.status == "resident"
    assert result.eviction_status == "possible_eviction"
    assert result.last_supported == loss.day


def test_attacker_staging_loss_is_not_residency_or_eviction():
    rows = activities([0, 7, 14, 21, 28, 35])
    losses = [HomeLoss(1, START + timedelta(days=40), CORP, "high_residency", (OTHER,), (9900001,)),
              HomeLoss(2, START + timedelta(days=43), OTHER, "high_residency", (CORP,), (), 9900001)]
    result = assess(rows, 50, losses)
    assert result[OTHER].status == "unclassified"
    assert result[OTHER].eviction_status is None
    assert result[OTHER].evidence["attacker_staging_loss_ids"] == [2]


def test_visitor_filter_uses_fraction_not_any_opposition():
    rows = activities(range(-35, 84, 7)) + activities(range(0, 84, 7), OTHER)
    fights = [Combat(i, START + timedelta(days=(i % 12) * 7), CORP, (OTHER,)) for i in range(20)]
    result = assess(rows, 84, combats=fights)
    assert result[OTHER].status == "unclassified"
    assert result[CORP].status == "resident"
    # A single clash cannot erase either residential history.
    assert assess(rows, 84, combats=fights[:1])[OTHER].status == "resident"


def test_future_losses_and_ineligible_systems_do_not_establish_residents():
    rows = activities([0, 7, 14, 21, 28, 35])
    losses = [HomeLoss(1, START + timedelta(days=90), OTHER, "high_residency", (CORP,))]
    assert OTHER not in assess(rows, 35, losses)
    assert assess(rows, 35, eligibility=replace(ELIGIBILITY, residency_inference_allowed=False))[CORP].status == "unclassified"


def test_configuration_changes_are_validated():
    import pytest
    with pytest.raises(ValueError):
        replace(DEFAULT_EPISODE_CONFIG, departure_days=30)


def test_continuing_resident_does_not_have_to_reestablish_six_days():
    rows = activities([0, 7, 14, 21, 28, 35, 60, 80, 100, 120, 140, 160, 180, 200])
    assert assess(rows, 200)[CORP].status == "resident"


def test_return_does_not_reverse_historical_eviction():
    rows = activities([0, 7, 14, 21, 28, 35, 220, 227, 234, 241, 248, 255])
    loss = HomeLoss(1, START + timedelta(days=40), CORP, "high_residency", (OTHER,))
    result = assess(rows, 255, [loss])[CORP]
    assert result.status == "resident"
    assert result.campaigns[0].status == "likely_evicted"
    assert result.episodes[0].status == "likely_evicted"


def test_later_missing_archives_do_not_reverse_an_established_departure():
    rows = activities([0, 7, 14, 21, 28, 35, 220, 227, 234, 241, 248, 255])
    covered = {START + timedelta(days=n) for n in range(131)}
    result = assess(rows, 255, covered=covered)[CORP]
    assert len(result.episodes) == 2
    assert result.episodes[0].departure_detected == START + timedelta(days=125)


def test_departure_detection_is_first_sufficient_coverage_date_and_stays_stable():
    rows = activities([0, 7, 14, 21, 28, 35])
    covered = {START + timedelta(days=n) for n in range(181) if not 36 <= n <= 45}
    first = assess(rows, 140, covered=covered)[CORP].episodes[0].departure_detected
    later = assess(rows, 180, covered=covered)[CORP].episodes[0].departure_detected
    assert first == later == START + timedelta(days=135)


def test_attacker_home_loss_does_not_revive_old_residents_or_hunters():
    rows = activities(range(-35, 84, 7)) + activities(range(0, 84, 7), OTHER)
    hunter = [Combat(n, START + timedelta(days=(n % 12) * 7), CORP, (OTHER,)) for n in range(20)]
    loss = HomeLoss(100, START + timedelta(days=84), OTHER, "high_residency", (CORP,))
    result = assess(rows, 89, [loss], hunter)
    assert result[OTHER].status == "unclassified"
    assert result[CORP].eviction_status is None


def test_combat_return_needs_multiple_post_loss_days_before_maintenance():
    rows = activities([0, 7, 14, 21, 28, 35, 43])
    loss = HomeLoss(100, START + timedelta(days=40), CORP, "high_residency", (OTHER,))
    assert assess(rows, 45, [loss])[CORP].eviction_status == "possible_eviction"


def test_unknown_single_home_destroyed_by_residents_is_not_their_home():
    rows = activities([0, 7, 14, 21, 28, 35]) + activities([0, 7, 14, 21, 28, 35], 2100003)
    loss = HomeLoss(1, START + timedelta(days=75), OTHER, "medium_utility", (CORP,))
    result = assess(rows, 80, [loss])
    assert result[OTHER].status == "unclassified"
    assert result[CORP].eviction_status is None


def test_established_return_uses_new_persistence_without_repeating_newcomer_bar():
    rows = activities([0, 7, 14, 21, 28, 35, 220, 227])
    result = assess(rows, 227)[CORP]
    assert result.status == "resident"
    assert len(result.episodes) == 2


def test_structure_established_owner_can_recover_without_newcomer_persistence():
    losses = [HomeLoss(1, START + timedelta(days=40), CORP, "high_residency", (OTHER,)),
              HomeLoss(2, START + timedelta(days=41), CORP, "high_residency", (OTHER,))]
    rows = activities([50, 57])
    result = assess(rows, 100, losses)[CORP]
    assert result.last_supported == START + timedelta(days=57)
    assert result.eviction_status == "residency_maintained"


def test_incumbent_fighting_incoming_resident_keeps_its_owned_home_evidence():
    rows = activities([0, 7, 14, 21, 28, 35]) + activities([65, 72, 79, 86, 93, 100], OTHER)
    losses = [HomeLoss(1, START + timedelta(days=110), OTHER, "high_residency", (CORP,)),
              HomeLoss(2, START + timedelta(days=113), CORP, "high_residency", (OTHER,))]
    result = assess(rows, 115, losses)[CORP]
    assert result.status == "resident"
    assert result.last_supported == START + timedelta(days=113)
    assert result.eviction_status == "possible_eviction"


def test_infill_fights_bridge_home_losses_in_one_campaign():
    rows = activities([0, 7, 14, 21, 28, 35])
    losses = [HomeLoss(1, START + timedelta(days=40), CORP, "high_residency", (OTHER,)),
              HomeLoss(2, START + timedelta(days=70), CORP, "high_residency", (OTHER,))]
    fights = [Combat(3, START + timedelta(days=50), CORP, (OTHER,)),
              Combat(4, START + timedelta(days=60), OTHER, (CORP,))]
    result = assess(rows, 75, losses, fights)[CORP]
    assert len(result.campaigns) == 1
    assert result.campaigns[0].losses == [1, 2]
