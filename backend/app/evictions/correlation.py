"""Pure, deterministic correlation of public structure losses to residents."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum


class StructureTier(StrEnum):
    HIGH_RESIDENCY = "high_residency"
    MEDIUM_UTILITY = "medium_utility"
    LOW_POCO_POS = "low_poco_pos"


class CorrelationKind(StrEnum):
    DIRECT_RESIDENT_OWNER = "direct_resident_owner"
    SAME_ALLIANCE_RESIDENT = "same_alliance_resident"
    CO_DEFENDER_RESIDENT = "co_defender_resident"
    UNMATCHED = "unmatched"
    NOT_ASSESSABLE = "not_assessable"


@dataclass(frozen=True)
class StructureLoss:
    """A permanent public structure-loss observation, without a killmail FK."""

    killmail_id: int
    solar_system_id: int
    owner_corporation_id: int | None
    owner_alliance_id: int | None
    tier: StructureTier
    co_defender_corp_ids: tuple[int, ...] = ()
    can_anchor_structures: bool = True


@dataclass(frozen=True)
class ResidentCandidate:
    """An established resident snapshot supplied by the residency module."""

    corporation_id: int
    alliance_id: int | None
    score: float
    confidence: float


@dataclass(frozen=True)
class StructureLossCorrelation:
    """Correlation evidence only; it never asserts an eviction."""

    killmail_id: int
    affected_corporation_id: int | None
    kind: CorrelationKind
    eligible_for_assessment: bool
    rationale: dict[str, object]


def correlate_structure_loss(
    loss: StructureLoss,
    residents: tuple[ResidentCandidate, ...],
) -> StructureLossCorrelation:
    """Apply the specified holding-corp priority without guessing replacements.

    A POCO/POS low-tier loss and every non-anchorable system are retained as
    observations but cannot begin a player-structure eviction assessment.
    """
    ordered = tuple(
        sorted(
            residents,
            key=lambda item: (-item.score, -item.confidence, item.corporation_id),
        )
    )
    common = {
        "structure_tier": loss.tier.value,
        "resident_candidate_ids": [item.corporation_id for item in ordered],
        "co_defender_corp_ids": sorted(set(loss.co_defender_corp_ids)),
    }
    if loss.tier is StructureTier.LOW_POCO_POS:
        return StructureLossCorrelation(
            loss.killmail_id, None, CorrelationKind.NOT_ASSESSABLE, False,
            common | {"reason": "low_poco_pos_losses_do_not_start_eviction_assessments"},
        )
    if not loss.can_anchor_structures:
        return StructureLossCorrelation(
            loss.killmail_id, None, CorrelationKind.NOT_ASSESSABLE, False,
            common | {"reason": "system_cannot_anchor_player_structures"},
        )

    direct = _first(ordered, lambda item: item.corporation_id == loss.owner_corporation_id)
    if direct:
        return _matched(loss, direct, CorrelationKind.DIRECT_RESIDENT_OWNER, common)
    alliance = _first(
        ordered,
        lambda item: (
            loss.owner_alliance_id is not None
            and item.alliance_id == loss.owner_alliance_id
        ),
    )
    if alliance:
        return _matched(loss, alliance, CorrelationKind.SAME_ALLIANCE_RESIDENT, common)
    if loss.tier in (StructureTier.HIGH_RESIDENCY, StructureTier.MEDIUM_UTILITY):
        co_defender_ids = set(loss.co_defender_corp_ids)
        defender = _first(ordered, lambda item: item.corporation_id in co_defender_ids)
        if defender:
            return _matched(loss, defender, CorrelationKind.CO_DEFENDER_RESIDENT, common)
    return StructureLossCorrelation(
        loss.killmail_id, None, CorrelationKind.UNMATCHED, False,
        common | {"reason": "no_established_resident_owner_alliance_or_co_defender_match"},
    )


def _first(
    residents: tuple[ResidentCandidate, ...],
    predicate: Callable[[ResidentCandidate], bool],
) -> ResidentCandidate | None:
    # Keeping priority selection here makes equal-score ties stable and testable.
    for resident in residents:
        if predicate(resident):
            return resident
    return None


def _matched(
    loss: StructureLoss,
    resident: ResidentCandidate,
    kind: CorrelationKind,
    rationale: dict[str, object],
) -> StructureLossCorrelation:
    return StructureLossCorrelation(
        loss.killmail_id,
        resident.corporation_id,
        kind,
        True,
        rationale | {
            "reason": kind.value,
            "selected_resident_score": resident.score,
            "selected_resident_confidence": resident.confidence,
        },
    )
