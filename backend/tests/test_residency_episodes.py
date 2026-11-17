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


def assess(rows, day, losses=(), combats=(), covered=None, eligibility=ELIGIBILITY, config=DEFAULT_EPISODE_CONFIG, affiliations=()):
    return evaluate_system(activities=rows, losses=losses, combats=combats,
        covered_dates=covered if covered is not None else {START + timedelta(days=d) for d in range(day + 1)},
        eligibility=eligibility, as_of=START + timedelta(days=day), config=config,
        **({"affiliations":affiliations} if affiliations else {}))


def test_one_persistent_pilot_and_large_fleet_get_identical_labels():
    for pilots in [(1,), tuple(range(100))]:
        assert assess(activities([0, 7, 14, 21, 28, 35], pilots=pilots), 35)[CORP].status == "resident"
    assert assess(activities(range(7), pilots=tuple(range(100))), 6)[CORP].status == "unclassified"


def test_potential_requires_distinct_weeks_and_elapsed_persistence():
    assert assess(activities([0, 1, 7, 8, 14]), 14)[CORP].status == "potential_resident"


def test_first_episode_is_boundary_limited_when_public_activity_begins_at_archive_start():
    result = evaluate_system(
        activities=activities([0, 7, 14, 21, 28, 35]), losses=(), combats=(),
        covered_dates={START + timedelta(days=d) for d in range(131)},
        eligibility=ELIGIBILITY, as_of=START + timedelta(days=130), history_start=START,
    )[CORP]
    assert result.episodes[0].window_limited is True

    later = evaluate_system(
        activities=activities([30, 37, 44, 51, 58, 65]), losses=(), combats=(),
        covered_dates={START + timedelta(days=d) for d in range(131)},
        eligibility=ELIGIBILITY, as_of=START + timedelta(days=130), history_start=START,
    )[CORP]
    assert later.episodes[0].window_limited is False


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


def test_established_resident_returns_on_two_days_six_days_apart():
    for gap, expected in [(5, "likely_moved_out"), (6, "resident")]:
        rows = activities([0, 7, 14, 21, 28, 35, 220, 220 + gap])
        result = assess(rows, 220 + gap)[CORP]
        assert result.status == expected
        assert result.episodes[0].status == "likely_moved_out"
        if gap == 6:
            assert len(result.episodes) == 2
            assert result.last_supported == START + timedelta(days=226)
    # The shorter continuation span cannot establish a first residency.
    assert assess(activities([220, 226]), 226)[CORP].status == "unclassified"


def test_structure_established_owner_can_recover_without_newcomer_persistence():
    losses = [HomeLoss(1, START + timedelta(days=40), CORP, "high_residency", (OTHER,)),
              HomeLoss(2, START + timedelta(days=41), CORP, "high_residency", (OTHER,))]
    rows = activities([50, 64])
    result = assess(rows, 100, losses)[CORP]
    assert result.last_supported == START + timedelta(days=64)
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


def test_five_opposing_kills_on_three_days_exclude_a_potential_visitor():
    rows = activities(range(-35, 63, 7)) + activities([0, 14, 43], OTHER)
    fights = [Combat(n, START + timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate([0, 0, 14, 43, 43])]
    result = assess(rows, 60, combats=fights)[OTHER]
    assert result.status == "unclassified"
    assert result.evidence["visitor_filter_applied"]
    assert result.evidence["opposing_events"] == 5


def test_seventy_percent_opposition_excludes_a_false_established_resident():
    rows = activities(range(-35, 91, 7)) + activities(range(0, 91, 7), OTHER)
    fights = [Combat(n, START + timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate([0, 7, 14, 21, 28, 35, 42])]
    fights += [Combat(100 + n, START + timedelta(days=d), 2100003, (OTHER,))
               for n, d in enumerate([49, 56, 63])]
    result = assess(rows, 70, combats=fights)[OTHER]
    assert result.status == "unclassified"
    assert result.episodes == []


def test_one_large_battle_and_two_friendly_fire_days_do_not_exclude():
    rows = activities(range(-35, 91, 7)) + activities(range(0, 91, 7), OTHER)
    for dates in [[42] * 50, [42] * 25 + [49] * 25]:
        fights = [Combat(n, START + timedelta(days=d), CORP, (OTHER,))
                  for n, d in enumerate(dates)]
        assert assess(rows, 70, combats=fights)[OTHER].status == "resident"


def test_opposition_window_expires_without_reviving_hostile_establishment():
    rows = activities(range(-35, 201, 7)) + activities(range(0, 64, 7), OTHER)
    fights = [Combat(n, START + timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate(range(0, 64, 7))]
    result = assess(rows, 200, combats=fights)[OTHER]
    assert result.evidence["opposing_events"] == 0
    assert result.episodes == []
    assert result.status == "unclassified"
    # A later independent period can establish residency afresh.
    result = assess(rows + activities(range(140, 183, 7), OTHER), 200, combats=fights)[OTHER]
    assert result.status == "resident"
    assert result.episodes[0].first_supported >= START + timedelta(days=140)


def test_multiple_unknown_homes_killed_by_locals_cannot_establish_owner():
    rows = activities(range(-35, 91, 7))
    losses = [HomeLoss(n, START + timedelta(days=d), OTHER, "medium_utility", (CORP,))
              for n, d in [(1, 60), (2, 61)]]
    result = assess(rows, 70, losses)
    assert result[OTHER].status == "unclassified"
    assert result[OTHER].episodes == []
    assert result[OTHER].evidence["excluded_home_losses"] == {
        1: "destroyed_by_established_residents", 2: "destroyed_by_established_residents"}
    assert result[CORP].campaigns == []


def test_recently_established_locals_still_exclude_unknown_towers():
    rows = activities([0, 7, 14, 21, 28, 35])
    losses = [HomeLoss(n, START + timedelta(days=d), OTHER, "medium_utility", (CORP,))
              for n, d in [(1, 40), (2, 41)]]
    result = assess(rows, 45, losses)
    assert result[OTHER].status == "unclassified"
    assert len(result[OTHER].evidence["excluded_home_losses"]) == 2


def test_symmetric_combat_does_not_choose_a_resident_by_corporation_id():
    rows = activities(range(0, 71, 7)) + activities(range(0, 71, 7), OTHER)
    outcomes = []
    for victim, attacker in [(CORP, OTHER), (OTHER, CORP)]:
        fights = [Combat(n, START + timedelta(days=d), victim, (attacker,))
                  for n, d in enumerate(range(0, 71, 7))]
        result = assess(rows, 75, combats=fights)
        outcomes.append((result[victim].status, result[attacker].status))
    assert outcomes[0] == outcomes[1]


def test_early_accident_does_not_erase_later_independent_establishment():
    rows = activities(range(-35, 181, 7)) + activities([0,7,14,21,28,35,42,80,87], OTHER)
    fights = [Combat(1, START, CORP, (OTHER,))]
    fights += [Combat(10+n, START+timedelta(days=d), 2100003, (OTHER,))
               for n,d in enumerate([7,14,21,28,35,42])]
    fights += [Combat(100+n, START+timedelta(days=80+n//10*7), CORP, (OTHER,))
               for n in range(20)]
    assert assess(rows,42,combats=fights)[OTHER].status == "resident"
    for cutoff in [87,180]:
        assert assess(rows,cutoff,combats=fights)[OTHER].episodes


def test_ownership_established_incumbent_is_a_local_anchor_before_combat():
    rows = activities(range(10,81,7)) + activities(range(10,81,7), OTHER)
    losses = [HomeLoss(n,START+timedelta(days=d),CORP,"medium_utility",(2100003,))
              for n,d in [(1,0),(2,1)]]
    fights = [Combat(100+n,START+timedelta(days=d),CORP,(OTHER,))
              for n,d in enumerate(range(10,81,7))]
    result = assess(rows,100,losses,fights)
    assert result[CORP].status == "resident"
    assert result[CORP].eviction_status == "residency_maintained"
    assert result[OTHER].status == "unclassified"


def test_fighting_a_rejected_visitor_does_not_count_as_fighting_residents():
    third = 2100003
    rows = activities(range(-35,161,7)) + activities(range(0,78,7), OTHER) + activities(range(90,154,7), third)
    fights = [Combat(n,START+timedelta(days=d),CORP,(OTHER,)) for n,d in enumerate(range(0,78,7))]
    fights += [Combat(100+n,START+timedelta(days=d),OTHER,(third,)) for n,d in enumerate(range(90,154,7))]
    result = assess(rows,160,combats=fights)
    assert result[OTHER].status == "unclassified"
    assert result[third].status == "resident"
    assert result[third].evidence["opposition_excluded_activity_days"] == []


def test_rejected_towers_cannot_protect_a_second_hostile_visit():
    rows = activities(range(-35,181,7)) + activities([0,7,14,21,28,35,140,147,154,161,168,175], OTHER)
    fights = [Combat(n,START+timedelta(days=d),CORP,(OTHER,))
              for n,d in enumerate([0,7,14,21,28,35,140,147,154,161,168,175])]
    losses = [HomeLoss(n,START+timedelta(days=d),OTHER,"medium_utility",(CORP,)) for n,d in [(100,80),(101,81)]]
    result = assess(rows,180,losses,fights)[OTHER]
    assert result.status == "unclassified"
    assert len(result.evidence["excluded_home_losses"]) == 2


def test_ambiguous_return_preserves_both_genuine_earlier_episodes():
    dates = [0,7,14,21,28,35] + list(range(200,271,7))
    rows = activities(dates) + activities(dates, OTHER)
    fights = [Combat(n,START+timedelta(days=d),CORP,(OTHER,))
              for n,d in enumerate(range(200,271,7))]
    result = assess(rows,275,combats=fights)
    for cid in [CORP,OTHER]:
        assert result[cid].status == "likely_moved_out"
        assert result[cid].episodes[0].last_supported == START + timedelta(days=35)


def test_three_dense_days_renew_an_established_resident_without_establishing_a_newcomer():
    assert assess(activities([100,103,106]),115)[CORP].status == "unclassified"
    result = assess(activities([0,7,14,21,28,35,100,103,106]),115)[CORP]
    assert result.status == "resident"
    assert result.last_supported == START + timedelta(days=106)


def test_eviction_at_sixty_days_is_separate_from_ninety_day_departure():
    rows = activities([0,7,14,21,28,35])
    loss = HomeLoss(1,START+timedelta(days=40),CORP,"high_residency",(OTHER,))
    assert assess(rows,99,[loss])[CORP].eviction_status == "possible_eviction"
    result = assess(rows,100,[loss])[CORP]
    assert result.status == "likely_evicted"
    assert result.episodes[-1].status == "likely_evicted"
    assert result.episodes[-1].departure_detected == START + timedelta(days=100)
    assert assess(rows,100)[CORP].status == "potential_resident"


def test_brief_post_loss_activity_without_sustained_recovery_does_not_prevent_eviction():
    rows = activities([0,7,14,21,28,35,50,53,56])
    loss = HomeLoss(1,START+timedelta(days=40),CORP,"high_residency",(OTHER,))
    result = assess(rows,105,[loss])[CORP]
    assert result.eviction_status == "likely_evicted"
    assert result.episodes[0].status == "likely_evicted"


def test_return_after_sixty_day_eviction_preserves_old_episode():
    rows = activities([0,7,14,21,28,35,110,113,116])
    loss = HomeLoss(1,START+timedelta(days=40),CORP,"high_residency",(OTHER,))
    result = assess(rows,120,[loss])[CORP]
    assert result.status == "resident"
    assert len(result.episodes) == 2
    assert result.episodes[0].status == "likely_evicted"
    assert result.episodes[0].departure_detected == START + timedelta(days=100)


def test_stale_same_system_residency_cannot_inherit_a_holding_loss():
    rows = activities([0,7,14,21,28,35]) + activities(range(50,121,7),OTHER)
    loss = HomeLoss(1,START+timedelta(days=115),2100003,"high_residency",(2100004,))
    result = assess(rows,185,[loss])
    assert result[CORP].status == "likely_moved_out"
    assert result[CORP].eviction_status is None
    assert result[CORP].last_supported == START + timedelta(days=35)
    assert result[OTHER].eviction_status == "likely_evicted"


def test_missing_post_loss_coverage_cannot_confirm_early_eviction():
    rows = activities([0,7,14,21,28,35])
    loss = HomeLoss(1,START+timedelta(days=40),CORP,"high_residency",(OTHER,))
    result = assess(rows,110,[loss],covered={START+timedelta(days=d) for d in range(50)})[CORP]
    assert result.eviction_status == "possible_eviction"
    assert result.status == "potential_resident"


def test_another_members_fights_cannot_merge_away_a_confirmed_holding_eviction():
    holder, attacker = OTHER, 2100003
    rows = activities(range(0,113,7))
    losses = [HomeLoss(n,START+timedelta(days=d),holder,"high_residency",(attacker,))
              for n,d in [(1,40),(2,41),(3,110)]]
    fights = [Combat(100+n,START+timedelta(days=d),CORP,(attacker,))
              for n,d in enumerate(range(42,113,7))]
    before = assess(rows,101,losses,fights)[holder]
    assert before.status == "likely_evicted"
    returned = assess(rows,110,losses,fights)[holder]
    assert returned.status == "resident"
    assert len(returned.episodes) == 2
    assert returned.episodes[0].status == "likely_evicted"
    assert returned.episodes[0].departure_detected == START+timedelta(days=101)
    assert returned.campaigns[0].detected_at == START+timedelta(days=101)
    later = assess(rows,180,losses,fights)[holder]
    assert later.campaigns[0].detected_at == START+timedelta(days=101)


def test_qualifying_recovery_on_eviction_deadline_is_not_a_quiet_day():
    rows = activities([0,7,14,21,28,35,86,97,100])
    loss = HomeLoss(1,START+timedelta(days=40),CORP,"high_residency",(OTHER,))
    result = assess(rows,100,[loss])[CORP]
    assert result.status == "resident"
    assert result.eviction_status == "residency_maintained"
    assert len(result.episodes) == 1


def test_allied_attackers_cannot_establish_unknown_pos_or_upwell_owners():
    for tier in ["medium_utility","high_residency"]:
        rows = activities(range(0,71,7))
        affiliations = [(CORP,START+timedelta(days=d),9900001) for d in range(0,71,7)]
        loss = HomeLoss(1,START+timedelta(days=60),OTHER,tier,(2100003,),(9900001,),9900002)
        result = assess(rows,70,[loss],affiliations=affiliations)
        assert result[OTHER].status == "unclassified"
        assert result[OTHER].evidence["excluded_home_losses"][1] == "destroyed_by_resident_alliance"
        assert result[CORP].eviction_status is None
        assert result[CORP].last_supported == START+timedelta(days=70)


def test_allied_attack_cannot_renew_a_quiet_residents_evidence_date():
    rows = activities([0,7,14,21,28,35])
    affiliations = [(CORP,START+timedelta(days=d),9900001) for d in [0,7,14,21,28,35]]
    loss = HomeLoss(1,START+timedelta(days=85),OTHER,"high_residency",(2100003,),(9900001,))
    result = assess(rows,90,[loss],affiliations=affiliations)
    assert result[CORP].eviction_status is None
    assert result[CORP].last_supported == START+timedelta(days=35)
    assert result[OTHER].status == "unclassified"


def test_later_local_confirmation_only_withholds_ambiguous_ownership():
    rows = activities([0,12,35,42,49,56,63,70])
    affiliations = [(CORP,START+timedelta(days=d),9900001) for d in [0,12,35,42,49,56,63,70]]
    loss = HomeLoss(1,START+timedelta(days=20),OTHER,"high_residency",(2100003,),(9900001,),9900002)
    early = assess(rows,20,[loss],affiliations=affiliations)
    assert early[CORP].status == "unclassified"
    assert early[OTHER].evidence["excluded_home_losses"] == {}
    later = assess(rows,70,[loss],affiliations=affiliations)
    assert later[OTHER].status == "unclassified"
    assert later[OTHER].evidence["excluded_home_losses"][1] == "unconfirmed_owner_opposed_local_alliance"
    assert later[CORP].episodes[0].first_supported > loss.day


def test_alliance_changes_do_not_rewrite_the_side_at_loss():
    rows = activities(range(0,85,7))
    affiliations = [(CORP,START+timedelta(days=d),9900001 if d<42 else 9900002)
                    for d in range(0,85,7)]
    loss = HomeLoss(1,START+timedelta(days=60),OTHER,"medium_utility",(2100003,),(9900001,),9900003)
    result = assess(rows,84,[loss],affiliations=affiliations)
    assert result[OTHER].evidence["excluded_home_losses"] == {}
    # Joining an attacker's alliance after the loss cannot affect that loss.
    affiliations = [(CORP,START+timedelta(days=d),9900002 if d<70 else 9900001)
                    for d in range(0,85,7)]
    result = assess(rows,84,[loss],affiliations=affiliations)
    assert result[OTHER].evidence["excluded_home_losses"] == {}


def test_real_prior_resident_is_preserved_when_local_alliance_destroys_home():
    rows = activities(range(0,71,7)) + activities([-35,-28,-21,-14,-7,0,7],OTHER)
    affiliations = [(CORP,START+timedelta(days=d),9900001) for d in range(0,71,7)]
    loss = HomeLoss(1,START+timedelta(days=60),OTHER,"high_residency",(2100003,),(9900001,),9900002)
    result = assess(rows,65,[loss],affiliations=affiliations)
    assert result[OTHER].status == "resident"
    assert result[OTHER].eviction_status == "possible_eviction"
    assert result[OTHER].evidence["excluded_home_losses"] == {}
    assert result[CORP].eviction_status is None


def test_earlier_owner_presence_is_not_erased_by_later_alliance_takeover():
    rows = activities(range(20,77,7)) + activities([0,7,14],OTHER)
    affiliations = [(CORP,START+timedelta(days=d),9900001) for d in range(20,77,7)]
    loss = HomeLoss(1,START+timedelta(days=25),OTHER,"high_residency",(2100003,),(9900001,),9900002)
    result = assess(rows,100,[loss],affiliations=affiliations)
    assert result[OTHER].status == "likely_evicted"
    assert result[OTHER].evidence["excluded_home_losses"] == {}


def test_structure_campaign_excludes_attackers_despite_diluted_opposition():
    rows = activities(range(0, 100, 7)) + activities([60, 67, 74], OTHER)
    fights = [Combat(n, START+timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate([60, 60, 67, 67, 74, 74])]
    fights += [Combat(100+n, START+timedelta(days=d), 2100003, (OTHER,))
               for n, d in enumerate([60]*10+[67]*10+[74]*10)]
    losses = [HomeLoss(200+n, START+timedelta(days=d), CORP, "high_residency", (OTHER,))
              for n, d in enumerate([67, 74])]
    result = assess(rows, 80, losses, fights)
    assert result[OTHER].status == "unclassified"
    assert result[OTHER].evidence["campaign_excluded_activity_days"]
    assert result[CORP].status == "resident"
    # Later independent establishment is allowed without reviving the operation.
    returned = assess(rows+activities(range(200, 236, 7), OTHER), 240, losses, fights)[OTHER]
    assert returned.status == "resident"
    assert returned.episodes[0].first_supported >= START+timedelta(days=200)


def test_structure_attack_days_complement_concentrated_hostile_ship_combat():
    rows = activities(range(0, 100, 7)) + activities([60, 67, 74], OTHER)
    fights = [Combat(n, START+timedelta(days=60), CORP, (OTHER,)) for n in range(6)]
    losses = [HomeLoss(100+n, START+timedelta(days=d), CORP, "medium_utility", (OTHER,))
              for n, d in enumerate([67, 74])]
    assert assess(rows, 80, losses, fights)[OTHER].status == "unclassified"


def test_campaign_exclusion_preserves_independently_established_incumbents():
    rows = activities(range(0, 100, 7)) + activities(range(0, 100, 7), OTHER)
    fights = [Combat(n, START+timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate([60, 60, 67, 67, 74, 74])]
    losses = [HomeLoss(100, START+timedelta(days=74), CORP, "high_residency", (OTHER,))]
    assert assess(rows, 80, losses, fights)[OTHER].status == "resident"


def test_old_filtered_hunting_cannot_supply_a_campaign_incumbent_exemption():
    visits = [20, 27, 34, 41, 48, 55, 90, 97, 104]
    rows = activities(range(0, 150, 7)) + activities(visits, OTHER)
    fights = [Combat(n, START+timedelta(days=d), CORP, (OTHER,))
              for n, d in enumerate([day for day in visits for _ in range(2)])]
    fights += [Combat(100+n, START+timedelta(days=d), 2100003, (OTHER,))
               for n, d in enumerate([90]*10+[97]*10+[104]*10)]
    loss = HomeLoss(200, START+timedelta(days=104), CORP, "high_residency", (OTHER,))
    result = assess(rows, 110, [loss], fights)[OTHER]
    assert result.status == "unclassified"
    assert str(START+timedelta(days=90)) in result.evidence["campaign_excluded_activity_days"]


def test_one_old_accident_does_not_revoke_a_minimally_established_incumbent():
    rows = activities(range(-50, 120, 7)) + activities([0, 7, 14, 21, 28, 35, 60, 67, 74], OTHER)
    fights = [Combat(1, START+timedelta(days=14), CORP, (OTHER,))]
    fights += [Combat(10+n, START+timedelta(days=d), CORP, (OTHER,))
               for n, d in enumerate([60, 60, 67, 67, 74, 74])]
    fights += [Combat(100+n, START+timedelta(days=d), 2100003, (OTHER,))
               for n, d in enumerate([60]*10+[67]*10+[74]*10)]
    loss = HomeLoss(200, START+timedelta(days=74), CORP, "high_residency", (OTHER,))
    assert assess(rows, 35, [loss], fights)[OTHER].status == "resident"
    result = assess(rows, 110, [loss], fights)[OTHER]
    assert result.status == "resident"
    assert result.last_supported == START+timedelta(days=74)


def test_multiple_earlier_homes_are_not_erased_by_future_local_confirmation():
    rows = activities([0, 12, 35, 42, 49, 56, 63, 70])
    affiliations = [(CORP, START+timedelta(days=d), 9900001) for d in [0, 12, 35, 42, 49, 56, 63, 70]]
    losses = [HomeLoss(n, START+timedelta(days=d), OTHER, "high_residency", (2100003,), (9900001,))
              for n, d in [(1, 20), (2, 21)]]
    before = assess(rows, 25, losses, affiliations=affiliations)[OTHER]
    later = assess(rows, 70, losses, affiliations=affiliations)[OTHER]
    assert before.status == later.status == "resident"
    assert later.evidence["excluded_home_losses"] == {}


def test_short_aftermath_burst_keeps_eviction_pending_without_erasing_residency():
    rows = activities([0, 7, 14, 21, 28, 35, 41, 42, 43, 44])
    loss = HomeLoss(1, START+timedelta(days=40), CORP, "high_residency", (OTHER,))
    result = assess(rows, 45, [loss])[CORP]
    assert result.status == "resident"
    assert result.eviction_status == "possible_eviction"


def test_sustained_sparse_recovery_is_separate_from_ordinary_continuation():
    loss = HomeLoss(1, START+timedelta(days=40), CORP, "high_residency", (OTHER,))
    rows = activities([0, 7, 14, 21, 28, 35, 50, 64])
    assert assess(rows, 65, [loss])[CORP].eviction_status == "residency_maintained"
    # Even a long interval must not reuse a campaign-only aftermath day.
    fights = [Combat(n+100, START+timedelta(days=d), CORP, (OTHER,)) for n, d in enumerate([41, 55])]
    rows = activities([0, 7, 14, 21, 28, 35, 41, 55])
    assert assess(rows, 60, [loss], fights)[CORP].eviction_status == "possible_eviction"


def test_single_quiet_home_can_support_ownership_based_eviction_after_covered_inactivity():
    loss = HomeLoss(1, START+timedelta(days=40), CORP, "medium_utility", (OTHER,))
    assert assess([], 99, [loss])[CORP].status == "unclassified"
    result = assess([], 100, [loss])[CORP]
    assert result.status == "likely_evicted"
    assert result.episodes[0].first_supported == loss.day
    assert result.episodes[0].departure_detected == START+timedelta(days=100)
    assert result.evidence["ownership_only_eviction"] is True
    # One isolated return cannot erase the old eviction.
    later = assess(activities([150]), 150, [loss])[CORP]
    assert later.status == "likely_evicted"
    assert later.episodes[0].departure_detected == START+timedelta(days=100)


def test_ownership_only_eviction_cannot_seed_other_owners_or_revive_on_one_shared_fight():
    attacker = 2100003
    loss = HomeLoss(1, START, CORP, "medium_utility", (attacker,))
    later = HomeLoss(2, START+timedelta(days=15), OTHER, "high_residency", (attacker,))
    rows = activities([10])
    fights = [Combat(3, START+timedelta(days=10), CORP, (attacker,))]
    result = assess(rows, 65, [loss, later], fights)
    assert result[OTHER].status == "unclassified"
    assert result[CORP].last_supported == START
    assert len(result[CORP].campaigns) == 1
    # The ordinary six-day return shortcut also requires stronger prior
    # establishment than this ownership-only past inference.
    result = assess(activities([20, 26]), 65,
                    [loss, HomeLoss(6, START+timedelta(days=30), OTHER, "high_residency", (attacker,))])
    assert result[OTHER].status == "unclassified"
    assert result[CORP].last_supported == START
    # A weak former owner's isolated later presence cannot associate it with a
    # different resident's eviction and manufacture a new resident episode.
    rows = activities([150]) + activities(range(100, 150, 7), OTHER)
    late_loss = HomeLoss(4, START+timedelta(days=150), OTHER, "high_residency", (attacker,))
    fights = [Combat(5, START+timedelta(days=150), CORP, (attacker,))]
    result = assess(rows, 155, [loss, late_loss], fights)[CORP]
    assert result.status == "likely_evicted"
    assert len(result.episodes) == len(result.campaigns) == 1


def test_three_and_four_visit_days_cannot_establish_potential_residency():
    for offsets in ([0, 7, 14], [0, 7, 14, 21]):
        assert assess(activities(offsets), offsets[-1])[CORP].status == "unclassified"


def test_five_days_still_require_three_weeks_and_fourteen_day_span():
    assert assess(activities([0, 1, 7, 8, 14]), 14)[CORP].status == "potential_resident"
    assert assess(activities([0, 1, 2, 3, 14]), 14)[CORP].status == "unclassified"
    assert assess(activities([0, 1, 7, 8, 13]), 13)[CORP].status == "unclassified"
    assert assess(activities([0, 7, 14, 21, 28, 35]), 35)[CORP].status == "resident"
