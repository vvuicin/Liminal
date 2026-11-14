"""Direct character/system evidence kept distinct from corporation residency."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable

from app.residency.scoring import NPC_CORPORATION_CUTOFF


@dataclass(frozen=True)
class CharacterDailyActivity:
    character_id: int
    corporation_id: int | None
    solar_system_id: int
    day: date


@dataclass(frozen=True)
class CharacterHistoryConfig:
    version: str = "character-history-v1"
    window_days: int = 90
    minimum_direct_active_days: int = 6


@dataclass(frozen=True)
class CharacterHistoryScore:
    character_id: int
    solar_system_id: int
    direct_score: float
    corporation_score: float
    score: float
    confidence: float
    is_resident: bool
    evidence: dict[str, object]


DEFAULT_CHARACTER_HISTORY_CONFIG = CharacterHistoryConfig()


def score_character_system(
    *,
    character_id: int,
    solar_system_id: int,
    activities: Iterable[CharacterDailyActivity],
    corporation_evidence: dict[int, float],
    covered_days: int,
    as_of: date,
    config: CharacterHistoryConfig = DEFAULT_CHARACTER_HISTORY_CONFIG,
) -> CharacterHistoryScore:
    """Score public direct activity without treating corporation homes as identity."""
    first_day = as_of.fromordinal(as_of.toordinal() - config.window_days + 1)
    relevant = [
        item for item in activities
        if item.character_id == character_id
        and item.solar_system_id == solar_system_id
        and first_day <= item.day <= as_of
    ]
    direct_days = len({item.day for item in relevant})
    direct_score = min(100.0, direct_days * 10.0)
    memberships = {item.corporation_id for item in relevant if item.corporation_id is not None}
    npc_only = bool(memberships) and all(item < NPC_CORPORATION_CUTOFF for item in memberships)
    corporation_score = 0.0 if npc_only else float(corporation_evidence.get(solar_system_id, 0.0))
    other_corporation_homes = any(
        score > 0 and system_id != solar_system_id
        for system_id, score in corporation_evidence.items()
    )
    relationship = (
        "direct_evidence_conflicts_with_corporation_home"
        if direct_score > 0 and other_corporation_homes
        else "direct_and_corporation_evidence"
        if direct_score > 0 and corporation_score > 0
        else "direct_evidence"
    )
    if npc_only:
        corporation_evidence_label = "excluded_npc_membership"
    elif corporation_score:
        corporation_evidence_label = "same_system_corporation_evidence"
    else:
        corporation_evidence_label = "no_same_system_corporation_evidence"
    score = max(direct_score, corporation_score * 0.5)
    coverage_ratio = min(1.0, max(0.0, covered_days / config.window_days))
    return CharacterHistoryScore(
        character_id=character_id,
        solar_system_id=solar_system_id,
        direct_score=direct_score,
        corporation_score=corporation_score,
        score=score,
        confidence=round(min(1.0, score / 100.0) * (0.5 + coverage_ratio / 2), 4),
        is_resident=direct_days >= config.minimum_direct_active_days or corporation_score >= 45.0,
        evidence={
            "relationship": relationship,
            "direct_active_days": direct_days,
            "corporation_evidence": corporation_evidence_label,
        },
    )
