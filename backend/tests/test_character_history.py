from datetime import date, timedelta

from app.history.character_scoring import (
    CharacterDailyActivity,
    CharacterHistoryConfig,
    score_character_system,
)


AS_OF = date(2026, 11, 13)


def test_direct_character_activity_can_differ_from_corporation_home() -> None:
    activities = tuple(
        CharacterDailyActivity(90000001, 2000001, 31000002, AS_OF - timedelta(days=day))
        for day in range(6)
    )

    score = score_character_system(
        character_id=90000001,
        solar_system_id=31000002,
        activities=activities,
        corporation_evidence={31000001: 80.0},
        covered_days=90,
        as_of=AS_OF,
    )

    assert score.is_resident is True
    assert score.direct_score > score.corporation_score
    assert score.evidence["relationship"] == "direct_evidence_conflicts_with_corporation_home"


def test_npc_membership_does_not_contribute_corporation_residency() -> None:
    score = score_character_system(
        character_id=90000002,
        solar_system_id=31000002,
        activities=(CharacterDailyActivity(90000002, 1000001, 31000002, AS_OF),),
        corporation_evidence={31000002: 95.0},
        covered_days=90,
        as_of=AS_OF,
    )

    assert score.corporation_score == 0.0
    assert score.evidence["corporation_evidence"] == "excluded_npc_membership"

