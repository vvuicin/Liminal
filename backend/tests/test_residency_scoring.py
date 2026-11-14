from datetime import date, timedelta

from app.residency.scoring import (
    DEFAULT_RESIDENCY_CONFIG,
    ConflictEvidence,
    CorporationDailyActivity,
    EvictionEvidence,
    ResidencyDisposition,
    SystemEligibility,
    score_corporation_system,
)

PLAYER_CORP = 2_100_000
HOME_SYSTEM = 31_000_005


def eligible_system(system_id: int = HOME_SYSTEM) -> SystemEligibility:
    return SystemEligibility(system_id, True, True, False)


def activity(day: date, *, corporation_id: int = PLAYER_CORP, system_id: int = HOME_SYSTEM,
             losses: int = 0, kills: int = 0, pilots: tuple[int, ...] = (),
             utility_losses: int = 0, pod_losses: int = 0, ratting_losses: int = 0,
             structure_losses: int = 0) -> CorporationDailyActivity:
    return CorporationDailyActivity(
        corporation_id, system_id, day, kills=kills, losses=losses,
        utility_losses=utility_losses, pod_losses=pod_losses,
        ratting_losses=ratting_losses, structure_losses=structure_losses,
        encounters=kills + losses, active_pilot_ids=pilots,
    )


def score(observations, *, eligibility=None, as_of=None):
    return score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=observations, eligibility=eligibility or eligible_system(), covered_days=90,
        as_of=as_of,
    )


def test_default_configuration_is_versioned_v9() -> None:
    assert DEFAULT_RESIDENCY_CONFIG.version == "corp-residency-v9"
    assert DEFAULT_RESIDENCY_CONFIG.window_days == 90
    assert DEFAULT_RESIDENCY_CONFIG.minimum_display_active_days == 3


def test_three_factor_formula_needs_persistence_before_resident_classification() -> None:
    start = date(2026, 10, 1)
    result = score([
        activity(start, losses=1, pilots=(1, 2)),
        activity(start + timedelta(days=7), losses=1, pilots=(2, 3)),
        activity(start + timedelta(days=14), losses=1, pilots=(4,)),
    ])
    assert result.disposition is ResidencyDisposition.VISITOR
    assert result.feature_breakdown == {
        "activity_presence_score": 30,
        "unique_pilot_score": 12,
        "local_loss_score": 12,
        "active_days": 3, "active_weeks": 3, "unique_pilots": 4, "local_losses": 3,
    }
    assert result.score == 54


def test_established_resident_requires_days_weeks_recency_and_gap_guards() -> None:
    start = date(2026, 8, 20)
    established = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    assert score(established).disposition is ResidencyDisposition.RESIDENT_CANDIDATE

    eviction_campaign = [
        activity(date(2026, 11, 7) + timedelta(days=offset), losses=10, pilots=tuple(range(20)))
        for offset in range(5)
    ]
    assert score(eviction_campaign).score == 100
    assert score(eviction_campaign).disposition is ResidencyDisposition.VISITOR


def test_six_days_across_five_weeks_can_be_a_likely_resident() -> None:
    start = date(2026, 9, 20)
    observations = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35)
    ]
    assert score(observations).disposition is ResidencyDisposition.RESIDENT_CANDIDATE


def test_potential_resident_meets_resident_evidence_but_fails_only_recency() -> None:
    start = date(2026, 8, 1)
    observations = [
        activity(start + timedelta(days=offset), losses=2, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    assert score(observations, as_of=start + timedelta(days=73)).disposition is ResidencyDisposition.POTENTIAL_RESIDENT


def test_potential_resident_allows_an_irregular_gap_when_90_day_evidence_is_sustained() -> None:
    start = date(2026, 8, 1)
    observations = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2, 3, 4))
        for offset in (0, 7, 14, 21, 28, 35, 42, 73)
    ]
    result = score(observations, as_of=start + timedelta(days=86))
    assert result.evidence["persistence"]["max_inactive_gap_days"] == 30
    assert result.disposition is ResidencyDisposition.POTENTIAL_RESIDENT


def test_confirmed_eviction_suppresses_current_residency_without_changing_score() -> None:
    start = date(2026, 8, 20)
    observations = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    baseline = score(observations)
    evicted = score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=observations, eligibility=eligible_system(), covered_days=90,
        eviction_evidence=EvictionEvidence(
            status="likely_evicted", confidence=.8, event_id="event-1",
        ),
    )
    assert baseline.disposition is ResidencyDisposition.RESIDENT_CANDIDATE
    assert evicted.score == baseline.score
    assert evicted.disposition is ResidencyDisposition.VISITOR
    assert evicted.evidence["eviction_assessment"]["suppresses_current_residency"] is True


def test_non_final_eviction_assessments_do_not_suppress_residency() -> None:
    start = date(2026, 8, 20)
    observations = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    for status in ("structure_lost", "assessment_pending", "possible_eviction", "uncertain", "residency_maintained"):
        result = score_corporation_system(
            corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
            activities=observations, eligibility=eligible_system(), covered_days=90,
            eviction_evidence=EvictionEvidence(status=status, confidence=.5, event_id="event-1"),
        )
        assert result.disposition is ResidencyDisposition.RESIDENT_CANDIDATE


def test_repeated_combat_with_established_resident_removes_only_potential_status() -> None:
    start = date(2026, 8, 1)
    observations = [
        activity(start + timedelta(days=offset), losses=2, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    suppressed = score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=observations, eligibility=eligible_system(), covered_days=90,
        as_of=start + timedelta(days=73),
        conflict_evidence=ConflictEvidence(8, 3, (2_100_001,)),
    )
    assert suppressed.disposition is ResidencyDisposition.VISITOR
    assert suppressed.evidence["resident_conflict_filter_applied"] is True
    assert suppressed.evidence["resident_conflict"]["conflict_share"] == 0.5


def test_conflict_filter_needs_events_days_and_majority_of_local_encounters() -> None:
    start = date(2026, 8, 1)
    observations = [
        activity(start + timedelta(days=offset), losses=2, pilots=(1, 2, 3))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    result = score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=observations, eligibility=eligible_system(), covered_days=90,
        as_of=start + timedelta(days=73),
        conflict_evidence=ConflictEvidence(7, 3, (2_100_001,)),
    )
    assert result.disposition is ResidencyDisposition.POTENTIAL_RESIDENT
    insufficient_days = score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=observations, eligibility=eligible_system(), covered_days=90,
        as_of=start + timedelta(days=73),
        conflict_evidence=ConflictEvidence(8, 2, (2_100_001,)),
    )
    assert insufficient_days.disposition is ResidencyDisposition.POTENTIAL_RESIDENT
    too_small_a_share = score_corporation_system(
        corporation_id=PLAYER_CORP, solar_system_id=HOME_SYSTEM,
        activities=[
            activity(start + timedelta(days=offset), losses=4, pilots=(1, 2, 3))
            for offset in (0, 7, 14, 21, 28, 35, 42, 49)
        ],
        eligibility=eligible_system(), covered_days=90,
        as_of=start + timedelta(days=73),
        conflict_evidence=ConflictEvidence(8, 3, (2_100_001,)),
    )
    assert too_small_a_share.disposition is ResidencyDisposition.POTENTIAL_RESIDENT


def test_recency_and_gap_exception_require_recent_reestablishment() -> None:
    start = date(2026, 8, 15)
    stale = [
        activity(start + timedelta(days=offset), losses=1, pilots=(1, 2))
        for offset in (0, 7, 14, 21, 28, 35, 42, 49)
    ]
    assert score(stale, as_of=date(2026, 11, 13)).disposition is ResidencyDisposition.POTENTIAL_RESIDENT

    resumed = stale + [
        activity(date(2026, 11, 5), losses=1, pilots=(1, 2)),
        activity(date(2026, 11, 12), losses=1, pilots=(1, 2)),
    ]
    assert score(resumed).disposition is ResidencyDisposition.RESIDENT_CANDIDATE


def test_one_or_two_active_days_never_become_resident_candidates() -> None:
    start = date(2026, 10, 1)
    result = score([
        activity(start, kills=100, losses=50, pilots=tuple(range(100)), utility_losses=50),
        activity(start + timedelta(days=1), kills=100, losses=50, pilots=tuple(range(100, 200)), structure_losses=10),
    ])
    assert result.disposition is ResidencyDisposition.VISITOR
    assert result.score == 20 + 30 + 20


def test_non_scoring_signals_do_not_change_v2_score() -> None:
    start = date(2026, 10, 1)
    baseline = [
        activity(start, losses=1, pilots=(1, 2)),
        activity(start + timedelta(days=7), losses=1, pilots=(1, 2)),
        activity(start + timedelta(days=14), losses=1, pilots=(3,)),
    ]
    altered = [
        activity(item.day, losses=item.losses, pilots=item.active_pilot_ids, kills=100,
                 utility_losses=99, pod_losses=99, ratting_losses=99, structure_losses=99)
        for item in baseline
    ]
    # Extra activity in other systems also cannot alter the target system score.
    altered.extend(activity(start + timedelta(days=day), system_id=31_000_100 + day, kills=100) for day in range(20))
    no_recurring_pilots = [
        activity(start, losses=1, pilots=(1,)),
        activity(start + timedelta(days=7), losses=1, pilots=(2,)),
        activity(start + timedelta(days=14), losses=1, pilots=(3,)),
    ]
    assert score(baseline).score == score(altered).score == score(no_recurring_pilots).score


def test_npc_corporation_remains_excluded() -> None:
    observations = [activity(date(2026, 10, 1) + timedelta(days=day), corporation_id=1_000_001, losses=1, pilots=(1,)) for day in (0, 7, 14)]
    result = score_corporation_system(corporation_id=1_000_001, solar_system_id=HOME_SYSTEM, activities=observations, eligibility=eligible_system(), covered_days=90)
    assert result.disposition is ResidencyDisposition.EXCLUDED_NPC
    assert result.score == result.confidence == 0


def test_thera_is_eligible_and_shattered_is_not_a_resident() -> None:
    observations = [activity(date(2026, 8, 20) + timedelta(days=day), losses=1, pilots=(1, 2)) for day in (0, 7, 14, 21, 28, 35, 42, 49)]
    thera = SystemEligibility(HOME_SYSTEM, True, False, True)
    assert score(observations, eligibility=thera).disposition is ResidencyDisposition.RESIDENT_CANDIDATE
    shattered = SystemEligibility(HOME_SYSTEM, False, False, False)
    assert score(observations, eligibility=shattered).disposition is ResidencyDisposition.VISITOR
