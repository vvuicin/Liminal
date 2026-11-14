"""Pure deterministic scoring for player-corporation residency candidates.

This module intentionally accepts already-aggregated J-space observations and
system eligibility as values.  It makes no database or network calls, which
keeps the scoring rules reproducible and independently testable.
"""
from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

NPC_CORPORATION_CUTOFF = 2_000_000


class ResidencyDisposition(StrEnum):
    """A corporation's relationship to one candidate J-system."""

    EXCLUDED_NPC = "excluded_npc"
    VISITOR = "visitor"
    POTENTIAL_RESIDENT = "potential_resident"
    RESIDENT_CANDIDATE = "resident_candidate"


@dataclass(frozen=True)
class ResidencyScoringConfig:
    """Versioned, explainable scoring parameters for corporation residency."""

    version: str = "corp-residency-v11"
    window_days: int = 90
    minimum_display_active_days: int = 3
    resident_score_threshold: float = 45.0
    minimum_resident_active_days: int = 6
    minimum_resident_active_weeks: int = 5
    recency_days: int = 21
    max_inactive_gap_days: int = 28
    gap_exception_recent_days: int = 14
    gap_exception_minimum_active_days: int = 2
    conflict_filter_minimum_events: int = 5
    conflict_filter_window_days: int = 7
    conflict_filter_established_minimum_active_days: int = 15
    conflict_filter_established_minimum_active_weeks: int = 8
    minimum_coverage_ratio: float = 0.7

    def __post_init__(self) -> None:
        if self.window_days <= 0:
            raise ValueError("window_days must be positive")
        if self.minimum_display_active_days < 1:
            raise ValueError("minimum_display_active_days must be positive")
        if min(
            self.minimum_resident_active_days,
            self.minimum_resident_active_weeks,
            self.recency_days,
            self.max_inactive_gap_days,
            self.gap_exception_recent_days,
            self.gap_exception_minimum_active_days,
            self.conflict_filter_minimum_events,
            self.conflict_filter_window_days,
            self.conflict_filter_established_minimum_active_days,
            self.conflict_filter_established_minimum_active_weeks,
        ) < 1:
            raise ValueError("persistence configuration values must be positive")
        if not 0 <= self.minimum_coverage_ratio <= 1:
            raise ValueError("minimum_coverage_ratio must be within [0, 1]")


@dataclass(frozen=True)
class SystemEligibility:
    """Eligibility facts imported from authoritative wormhole metadata."""

    solar_system_id: int
    residency_inference_allowed: bool
    can_anchor_structures: bool
    has_npc_stations: bool


@dataclass(frozen=True)
class CorporationDailyActivity:
    """One already-derived corporation/system/day aggregate observation."""

    corporation_id: int
    solar_system_id: int
    day: date
    kills: int = 0
    losses: int = 0
    utility_losses: int = 0
    pod_losses: int = 0
    ratting_losses: int = 0
    structure_losses: int = 0
    encounters: int = 0
    active_pilot_ids: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.corporation_id <= 0 or self.solar_system_id <= 0:
            raise ValueError("corporation_id and solar_system_id must be positive")
        for value in (
            self.kills,
            self.losses,
            self.utility_losses,
            self.pod_losses,
            self.ratting_losses,
            self.structure_losses,
            self.encounters,
        ):
            if value < 0:
                raise ValueError("daily activity counts cannot be negative")


@dataclass(frozen=True)
class ResidencyScore:
    """An explainable result, not a probability or a persistence side effect."""

    corporation_id: int
    solar_system_id: int
    disposition: ResidencyDisposition
    score: float
    confidence: float
    config_version: str
    feature_breakdown: dict[str, float | int]
    evidence: dict[str, object]


@dataclass(frozen=True)
class ConflictEvidence:
    """Pre-aggregated opposing combat with established local residents."""

    opposing_events: int = 0
    opposing_days: int = 0
    resident_corporation_ids: tuple[int, ...] = ()
    maximum_events_in_week: int = 0


@dataclass(frozen=True)
class EvictionEvidence:
    """Latest public eviction conclusion for a corporation/system pair.

    This is a classification guard, not a numeric score input: the residency
    score remains the transparent three-factor activity calculation.
    """

    status: str
    confidence: float
    event_id: str
    first_loss_at: date | None = None
    last_loss_at: date | None = None
    last_assessed_at: date | None = None


def load_default_config() -> ResidencyScoringConfig:
    """Load the checked-in, versioned scoring parameters once at startup."""
    config_path = Path(__file__).with_name("default_config.json")
    with config_path.open(encoding="utf-8") as config_file:
        return ResidencyScoringConfig(**json.load(config_file))


DEFAULT_RESIDENCY_CONFIG = load_default_config()


def score_corporation_system(
    *,
    corporation_id: int,
    solar_system_id: int,
    activities: Iterable[CorporationDailyActivity],
    eligibility: SystemEligibility,
    covered_days: int,
    as_of: date | None = None,
    config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
    conflict_evidence: ConflictEvidence | None = None,
    eviction_evidence: EvictionEvidence | None = None,
) -> ResidencyScore:
    """Score one candidate from activity days, unique pilots, and local losses only."""
    relevant = [item for item in activities if item.corporation_id == corporation_id]
    window_end = as_of or max((item.day for item in relevant), default=date.min)
    windowed = _windowed(relevant, config.window_days, window_end)
    candidate = [item for item in windowed if item.solar_system_id == solar_system_id]
    metrics = _metrics(candidate, window_end, config)
    coverage_ratio = min(1.0, max(0.0, covered_days / config.window_days))
    base_features: dict[str, float | int] = {
        "activity_presence_score": min(50, metrics["active_days"] * 10),
        "unique_pilot_score": min(30, metrics["unique_pilots"] * 3),
        "local_loss_score": min(20, metrics["local_losses"] * 4),
        "active_days": metrics["active_days"],
        "active_weeks": metrics["active_weeks"],
        "unique_pilots": metrics["unique_pilots"],
        "local_losses": metrics["local_losses"],
    }
    evidence = _evidence(
        metrics, coverage_ratio, config, conflict_evidence, eviction_evidence
    )

    if corporation_id < NPC_CORPORATION_CUTOFF:
        return _excluded_score(
            corporation_id,
            solar_system_id,
            ResidencyDisposition.EXCLUDED_NPC,
            config,
            base_features,
            evidence,
        )
    score = min(100.0, sum(float(base_features[name]) for name in (
        "activity_presence_score", "unique_pilot_score", "local_loss_score"
    )))
    score_qualified = (
        eligibility.residency_inference_allowed
        and metrics["active_days"] >= config.minimum_display_active_days
        and score >= config.resident_score_threshold
    )
    potential = score_qualified and _persistence_evidence_met(metrics, config)
    conflict_suppresses_residency = (
        score_qualified and _conflict_filter_matches(conflict_evidence, metrics, config)
    )
    if conflict_suppresses_residency:
        evidence["resident_conflict_filter_applied"] = True
    eviction_suppresses_current_residency = (
        eviction_evidence is not None and eviction_evidence.status == "likely_evicted"
    )
    if eviction_suppresses_current_residency:
        evidence["eviction_assessment"]["suppresses_current_residency"] = True
    disposition = (
        ResidencyDisposition.VISITOR
        if eviction_suppresses_current_residency or conflict_suppresses_residency
        else ResidencyDisposition.RESIDENT_CANDIDATE
        if score_qualified and _persistence_met(metrics, config)
        else ResidencyDisposition.POTENTIAL_RESIDENT if potential
        else ResidencyDisposition.VISITOR
    )
    # Coverage affects displayed confidence, but never the residency score.
    confidence = min(
        1.0,
        (score / 100.0)
        * (0.5 + coverage_ratio / 2),
    )
    evidence["thera_anchorability_not_used_as_guard"] = (
        eligibility.solar_system_id == 31_000_005
        and not eligibility.can_anchor_structures
        and eligibility.has_npc_stations
        and eligibility.residency_inference_allowed
    )
    return ResidencyScore(
        corporation_id=corporation_id,
        solar_system_id=solar_system_id,
        disposition=disposition,
        score=round(score, 4),
        confidence=round(confidence, 4),
        config_version=config.version,
        feature_breakdown=base_features,
        evidence=evidence,
    )


def rank_corporation_systems(
    *,
    corporation_id: int,
    activities: Iterable[CorporationDailyActivity],
    eligibility_by_system: dict[int, SystemEligibility],
    covered_days: int,
    as_of: date | None = None,
    config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
) -> list[ResidencyScore]:
    """Return deterministic best-first scores for observed candidate systems."""
    materialized = tuple(activities)
    candidate_systems = sorted(
        {
            item.solar_system_id
            for item in materialized
            if item.corporation_id == corporation_id and item.solar_system_id in eligibility_by_system
        }
    )
    scores = [
        score_corporation_system(
            corporation_id=corporation_id,
            solar_system_id=system_id,
            activities=materialized,
            eligibility=eligibility_by_system[system_id],
            covered_days=covered_days,
            as_of=as_of,
            config=config,
        )
        for system_id in candidate_systems
    ]
    return sorted(scores, key=lambda item: (-item.score, item.solar_system_id))


def config_as_dict(config: ResidencyScoringConfig) -> dict[str, object]:
    """Expose the exact versioned rule parameters for score provenance."""
    return asdict(config)


def _windowed(
    activities: list[CorporationDailyActivity], window_days: int, as_of: date | None
) -> list[CorporationDailyActivity]:
    if not activities:
        return []
    end_day = as_of or max(item.day for item in activities)
    earliest_day = end_day.fromordinal(end_day.toordinal() - window_days + 1)
    return [item for item in activities if earliest_day <= item.day <= end_day]


def _metrics(
    candidate: list[CorporationDailyActivity], as_of: date, config: ResidencyScoringConfig
) -> dict[str, int | date | None]:
    active_days = {item.day for item in candidate}
    ordered_days = sorted(active_days)
    last_active_day = ordered_days[-1] if ordered_days else None
    return {
        "active_days": len(active_days),
        "active_weeks": len({(day.isocalendar().year, day.isocalendar().week) for day in active_days}),
        "unique_pilots": len({pilot_id for item in candidate for pilot_id in item.active_pilot_ids}),
        "local_losses": sum(item.losses for item in candidate),
        "local_encounters": sum(item.encounters for item in candidate),
        "last_active_day": last_active_day,
        "days_since_last_active": (
            (as_of - last_active_day).days if last_active_day else config.window_days
        ),
        "max_inactive_gap_days": max(
            ((later - earlier).days - 1 for earlier, later in pairwise(ordered_days)),
            default=0,
        ),
        "active_days_last_gap_exception_window": sum(
            day >= as_of.fromordinal(as_of.toordinal() - config.gap_exception_recent_days)
            for day in active_days
        ),
    }


def _persistence_met(
    metrics: dict[str, int | date | None], config: ResidencyScoringConfig
) -> bool:
    return (
        metrics["active_days"] >= config.minimum_resident_active_days
        and metrics["active_weeks"] >= config.minimum_resident_active_weeks
        and metrics["days_since_last_active"] <= config.recency_days
        and (
            metrics["max_inactive_gap_days"] <= config.max_inactive_gap_days
            or metrics["active_days_last_gap_exception_window"]
            >= config.gap_exception_minimum_active_days
        )
    )


def _persistence_evidence_met(
    metrics: dict[str, int | date | None], config: ResidencyScoringConfig
) -> bool:
    """Allow a sustained, but temporarily irregular, corporation as potential."""
    return (
        metrics["active_days"] >= config.minimum_resident_active_days
        and metrics["active_weeks"] >= config.minimum_resident_active_weeks
    )


def _conflict_filter_matches(
    conflict: ConflictEvidence | None,
    metrics: dict[str, int | date | None],
    config: ResidencyScoringConfig,
) -> bool:
    if conflict is None or not metrics["local_encounters"]:
        return False
    return conflict.maximum_events_in_week >= config.conflict_filter_minimum_events


def _evidence(
    metrics: dict[str, int | date | None], coverage_ratio: float,
    config: ResidencyScoringConfig, conflict: ConflictEvidence | None,
    eviction: EvictionEvidence | None,
) -> dict[str, object]:
    return {
        "observed_activity": {
            "active_days": metrics["active_days"],
            "active_weeks": metrics["active_weeks"],
            "unique_pilots": metrics["unique_pilots"],
            "local_losses": metrics["local_losses"],
        },
        "observation_limitations": {
            "coverage_ratio": round(coverage_ratio, 4),
            "coverage_below_recommended": coverage_ratio < config.minimum_coverage_ratio,
            "absence_is_not_evidence_of_absence": True,
        },
        "persistence": {
            "active_days_required": config.minimum_resident_active_days,
            "active_weeks_required": config.minimum_resident_active_weeks,
            "last_active_day": metrics["last_active_day"].isoformat()
            if metrics["last_active_day"] else None,
            "days_since_last_active": metrics["days_since_last_active"],
            "max_inactive_gap_days": metrics["max_inactive_gap_days"],
            "active_days_last_14": metrics["active_days_last_gap_exception_window"],
        },
        "resident_conflict": {
            "opposing_events": conflict.opposing_events if conflict else 0,
            "opposing_days": conflict.opposing_days if conflict else 0,
            "maximum_events_in_week": conflict.maximum_events_in_week if conflict else 0,
            "opposing_resident_corporation_ids": list(conflict.resident_corporation_ids) if conflict else [],
            "conflict_share": round(
                (conflict.opposing_events / metrics["local_encounters"])
                if conflict and metrics["local_encounters"] else 0.0,
                4,
            ),
        },
        "eviction_assessment": {
            "status": eviction.status if eviction else None,
            "confidence": round(eviction.confidence, 4) if eviction else None,
            "event_id": eviction.event_id if eviction else None,
            "first_loss_at": eviction.first_loss_at.isoformat()
            if eviction and eviction.first_loss_at else None,
            "last_loss_at": eviction.last_loss_at.isoformat()
            if eviction and eviction.last_loss_at else None,
            "last_assessed_at": eviction.last_assessed_at.isoformat()
            if eviction and eviction.last_assessed_at else None,
            "suppresses_current_residency": False,
        },
    }


def _excluded_score(
    corporation_id: int,
    solar_system_id: int,
    disposition: ResidencyDisposition,
    config: ResidencyScoringConfig,
    feature_breakdown: dict[str, float | int],
    evidence: dict[str, object],
) -> ResidencyScore:
    return ResidencyScore(
        corporation_id=corporation_id,
        solar_system_id=solar_system_id,
        disposition=disposition,
        score=0.0,
        confidence=0.0,
        config_version=config.version,
        feature_breakdown=feature_breakdown,
        evidence=evidence,
    )
