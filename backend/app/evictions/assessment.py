"""Pure, coverage-aware public eviction assessment rules."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum


class EvictionStatus(StrEnum):
    STRUCTURE_LOST = "structure_lost"
    ASSESSMENT_PENDING = "assessment_pending"
    POSSIBLE_EVICTION = "possible_eviction"
    LIKELY_EVICTED = "likely_evicted"
    RESIDENCY_MAINTAINED = "residency_maintained"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class EvictionAssessmentConfig:
    version: str = "eviction-v1"
    pre_loss_days: int = 60
    minimum_pre_loss_days: int = 30
    immediate_hold_days: int = 7
    short_term_days: int = 14
    sustained_days: int = 30
    minimum_coverage_ratio: float = 0.7
    minimum_baseline_active_days: int = 4
    likely_evicted_activity_ratio: float = 0.3
    maintained_activity_ratio: float = 0.5


DEFAULT_EVICTION_CONFIG = EvictionAssessmentConfig()


@dataclass(frozen=True)
class ActivityWindow:
    days: int
    covered_days: int
    active_days: int
    unique_pilots: int
    encounters: int
    losses: int

    @property
    def coverage_ratio(self) -> float:
        return self.covered_days / self.days if self.days else 0.0

    @property
    def activity_rate(self) -> float:
        return self.active_days / self.covered_days if self.covered_days else 0.0

    def evidence(self) -> dict[str, float | int]:
        return {
            "days": self.days,
            "covered_days": self.covered_days,
            "coverage_ratio": round(self.coverage_ratio, 4),
            "active_days": self.active_days,
            "unique_pilots": self.unique_pilots,
            "encounters": self.encounters,
            "losses": self.losses,
        }


@dataclass(frozen=True)
class EvictionAssessment:
    status: EvictionStatus
    confidence: float
    rationale: dict[str, object]


def assess_eviction(
    *,
    first_loss_at: datetime,
    as_of: datetime,
    affected_corporation_id: int | None,
    pre_loss: ActivityWindow,
    post_loss: ActivityWindow,
    config: EvictionAssessmentConfig = DEFAULT_EVICTION_CONFIG,
) -> EvictionAssessment:
    """Return a conclusion from pre-aggregated public activity only.

    No result here is a claim that a corporation has physically left a system.
    The explicit time holds ensure a single structure loss cannot become an
    eviction conclusion on day zero.
    """
    age_days = max(0, (as_of.astimezone(UTC) - first_loss_at.astimezone(UTC)).days)
    evidence: dict[str, object] = {
        "age_days": age_days,
        "affected_corporation_id": affected_corporation_id,
        "pre_loss": pre_loss.evidence(),
        "post_loss": post_loss.evidence(),
        "config": asdict(config),
    }
    if affected_corporation_id is None:
        return _result(EvictionStatus.UNCERTAIN, 0.0, evidence, "no_correlated_resident")
    if age_days <= config.immediate_hold_days:
        return _result(EvictionStatus.STRUCTURE_LOST, 0.2, evidence, "immediate_hold_window")
    baseline_sufficient = (
        pre_loss.days >= config.minimum_pre_loss_days
        and pre_loss.coverage_ratio >= config.minimum_coverage_ratio
        and pre_loss.active_days >= config.minimum_baseline_active_days
    )
    post_coverage_sufficient = post_loss.coverage_ratio >= config.minimum_coverage_ratio
    if not baseline_sufficient or not post_coverage_sufficient:
        status = (
            EvictionStatus.ASSESSMENT_PENDING
            if age_days <= config.short_term_days
            else EvictionStatus.UNCERTAIN
        )
        return _result(status, 0.25, evidence, "baseline_or_coverage_insufficient")
    activity_ratio = post_loss.activity_rate / pre_loss.activity_rate if pre_loss.activity_rate else 0.0
    evidence["post_to_pre_activity_ratio"] = round(activity_ratio, 4)
    if activity_ratio >= config.maintained_activity_ratio:
        return _result(EvictionStatus.RESIDENCY_MAINTAINED, 0.8, evidence, "activity_recovered_or_continues")
    if age_days < config.short_term_days:
        return _result(EvictionStatus.ASSESSMENT_PENDING, 0.4, evidence, "short_term_observation")
    if age_days < config.sustained_days:
        return _result(EvictionStatus.POSSIBLE_EVICTION, 0.55, evidence, "meaningful_decline_not_yet_sustained")
    if activity_ratio <= config.likely_evicted_activity_ratio:
        return _result(EvictionStatus.LIKELY_EVICTED, 0.8, evidence, "sustained_decline_with_coverage")
    return _result(EvictionStatus.POSSIBLE_EVICTION, 0.6, evidence, "continued_but_material_decline")


def _result(
    status: EvictionStatus,
    confidence: float,
    evidence: dict[str, object],
    reason: str,
) -> EvictionAssessment:
    return EvictionAssessment(status, confidence, evidence | {"reason": reason})
