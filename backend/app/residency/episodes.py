"""Public-evidence corporation residency, evaluated chronologically and without I/O.

Pilot counts are diagnostics only. Structure facts, residential evidence dates,
and the date an inference becomes possible are deliberately different values.
"""
from __future__ import annotations

import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from functools import cache
from itertools import pairwise
from pathlib import Path

from app.residency.scoring import CorporationDailyActivity, SystemEligibility


@dataclass(frozen=True)
class EpisodeConfig:
    version: str = "corp-residency-v12"
    history_days: int = 365
    activity_window_days: int = 90
    potential_days: int = 3
    potential_weeks: int = 3
    potential_span_days: int = 14
    resident_days: int = 6
    resident_weeks: int = 4
    resident_span_days: int = 28
    continuation_window_days: int = 30
    continuation_days: int = 2
    continuation_span_days: int = 7
    resident_recency_days: int = 60
    departure_days: int = 90
    minimum_coverage_ratio: float = .9
    campaign_lookback_days: int = 30
    campaign_gap_days: int = 14
    campaign_max_days: int = 90
    structure_support_days: int = 180
    holding_minimum_homes: int = 2
    visitor_minimum_events: int = 10
    visitor_minimum_days: int = 3
    visitor_opposing_share: float = .8

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name == "version":
                if not value:
                    raise ValueError("version must not be empty")
            elif name in {"minimum_coverage_ratio", "visitor_opposing_share"}:
                if not 0 < value <= 1:
                    raise ValueError(f"{name} must be in (0, 1]")
            elif isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.departure_days <= self.resident_recency_days:
            raise ValueError("departure must follow resident recency")
        if self.resident_days < self.potential_days or self.resident_weeks < self.potential_weeks:
            raise ValueError("resident persistence must not be weaker than potential")
        if self.resident_span_days < self.potential_span_days:
            raise ValueError("resident span must not be weaker than potential")


DEFAULT_EPISODE_CONFIG = EpisodeConfig(**json.loads(
    Path(__file__).with_name("episode_config.json").read_text()
))


@dataclass(frozen=True)
class HomeLoss:
    killmail_id: int
    day: date
    owner_corporation_id: int | None
    tier: str
    attacker_corporation_ids: tuple[int, ...] = ()
    attacker_alliance_ids: tuple[int, ...] = ()
    owner_alliance_id: int | None = None


@dataclass(frozen=True)
class Combat:
    killmail_id: int
    day: date
    victim_corporation_id: int | None
    attacker_corporation_ids: tuple[int, ...]
    victim_alliance_id: int | None = None
    attacker_alliance_ids: tuple[int, ...] = ()
    victim_is_structure: bool = False


@dataclass
class Episode:
    first_supported: date
    last_supported: date
    status: str = "resident"
    departure_detected: date | None = None
    evidence_kind: str = "activity"


@dataclass
class CampaignAssessment:
    first_loss: date
    last_loss: date
    losses: list[int] = field(default_factory=list)
    owners: set[int] = field(default_factory=set)
    attackers: set[int] = field(default_factory=set)
    alliances: set[int] = field(default_factory=set)
    status: str = "possible_eviction"
    attribution: str = "same_system_residency"


@dataclass
class CorporationAssessment:
    corporation_id: int
    status: str = "unclassified"
    last_activity: date | None = None
    last_supported: date | None = None
    episodes: list[Episode] = field(default_factory=list)
    campaigns: list[CampaignAssessment] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)

    @property
    def eviction_status(self) -> str | None:
        return self.campaigns[-1].status if self.campaigns else None


def _weeks(days: list[date]) -> int:
    return len({(d.isocalendar().year, d.isocalendar().week) for d in days})


def _pattern(days: list[date], count: int, weeks: int, span: int) -> bool:
    return len(days) >= count and _weeks(days) >= weeks and (days[-1] - days[0]).days >= span


def evaluate_system(
    *, activities: Iterable[CorporationDailyActivity], losses: Iterable[HomeLoss],
    combats: Iterable[Combat], covered_dates: Iterable[date],
    eligibility: SystemEligibility, as_of: date,
    config: EpisodeConfig = DEFAULT_EPISODE_CONFIG,
    history_start: date | None = None,
) -> dict[int, CorporationAssessment]:
    """Infer one system using facts known by as_of, including per-entity returns.

    Coverage is archive completion, not event publication. Combat and ownership
    associations are bounded to an operation; no identity/alliance API is used.
    """
    first = history_start or as_of - timedelta(days=config.history_days - 1)
    if first > as_of:
        raise ValueError("history_start must not follow as_of")
    coverage = sorted({d for d in covered_dates if first <= d <= as_of})
    rows: dict[int, list[CorporationDailyActivity]] = defaultdict(list)
    for row in activities:
        if (row.solar_system_id == eligibility.solar_system_id
                and row.corporation_id >= 2_000_000 and first <= row.day <= as_of):
            rows[row.corporation_id].append(row)
    homes = sorted((loss for loss in losses if first <= loss.day <= as_of
                    and loss.owner_corporation_id and loss.owner_corporation_id >= 2_000_000
                    and loss.tier in {"high_residency", "medium_utility"}),
                   key=lambda loss: (loss.day, loss.killmail_id)) if eligibility.can_anchor_structures else []
    fights = sorted((e for e in combats if first <= e.day <= as_of), key=lambda e: (e.day, e.killmail_id))
    fights_by_corp: dict[int, list[Combat]] = defaultdict(list)
    for event in fights:
        for cid in set(event.attacker_corporation_ids) | {event.victim_corporation_id}:
            if cid is not None:
                fights_by_corp[cid].append(event)
    ids = set(rows) | {h.owner_corporation_id for h in homes}
    results = {i: CorporationAssessment(i) for i in sorted(ids)}
    if not eligibility.residency_inference_allowed:
        return results
    days = {i: sorted({r.day for r in rows[i] if r.active_pilot_ids and r.kills + r.losses > 0}) for i in ids}
    supporting: dict[int, dict[date, str]] = {i: {} for i in ids}

    @cache
    def departure_date(start: date, end: date) -> date | None:
        # A conclusion already supported on an earlier date cannot be undone by
        # later missing archives. Record the first defensible detection date.
        earliest = start + timedelta(days=config.departure_days)
        for ordinal in range(earliest.toordinal(), end.toordinal() + 1):
            day = date.fromordinal(ordinal)
            count = bisect_right(coverage, day) - bisect_right(coverage, start)
            if count / (day - start).days >= config.minimum_coverage_ratio:
                return day
        return None

    def quiet_supported(start: date, end: date) -> bool:
        return departure_date(start, end) is not None

    def pattern_at(i: int, day: date, resident: bool = True, window: int | None = None) -> bool:
        ds = days[i]
        ds = ds[bisect_left(ds, day - timedelta(days=(window or config.activity_window_days) - 1)):bisect_right(ds, day)]
        return _pattern(ds, config.resident_days if resident else config.potential_days,
                        config.resident_weeks if resident else config.potential_weeks,
                        config.resident_span_days if resident else config.potential_span_days)

    # Determine activity-supported days once. A checkpoint never creates evidence.
    for i in ids:
        prior = None
        for day in days[i]:
            recent = days[i][bisect_left(days[i], day - timedelta(days=config.continuation_window_days - 1)):bisect_right(days[i], day)]
            # Prior establishment permits a shorter return pattern. Episode
            # separation is still decided by covered departure evidence below.
            continuing = prior is not None
            if ((pattern_at(i, day) or continuing) and len(recent) >= config.continuation_days
                    and (recent[-1] - recent[0]).days >= config.continuation_span_days):
                supporting[i][day] = "activity"
                prior = day

    def last_support(i: int, day: date) -> date | None:
        return max((d for d in supporting[i] if d <= day), default=None)

    def was_established(i: int, day: date) -> bool:
        return last_support(i, day) is not None

    def resident_at(i: int, day: date) -> bool:
        last = last_support(i, day)
        return last is not None and (day - last).days < config.departure_days

    def opposed(i: int, event: Combat, corps: set[int], alliances: set[int]) -> bool:
        if event.victim_corporation_id == i:
            return bool(set(event.attacker_corporation_ids) & corps or set(event.attacker_alliance_ids) & alliances)
        return i in event.attacker_corporation_ids and (
            event.victim_corporation_id in corps or event.victim_alliance_id is not None and event.victim_alliance_id in alliances)

    activity_anchors = {i: tuple(sorted(supporting[i])) for i in ids}

    @cache
    def anchors_at(day: date) -> frozenset[int]:
        found = []
        for i, ds in activity_anchors.items():
            index = bisect_right(ds, day) - 1
            if index >= 0 and (day - ds[index]).days < config.departure_days:
                found.append(i)
        return frozenset(found)

    @cache
    def hunter_evidence(i: int, cutoff: date):
        involved = [e for e in fights_by_corp[i] if e.day <= cutoff and not e.victim_is_structure]
        opposing = []
        for event in involved:
            opponents = set(event.attacker_corporation_ids) if event.victim_corporation_id == i else {event.victim_corporation_id}
            if (opponents - {i}) & anchors_at(event.day):
                opposing.append(event)
        # Earlier events with no identifiable local resident are unassessable,
        # not evidence of independence. This matters at the retained-year edge.
        assessable = [e for e in involved if len(anchors_at(e.day)) > 1
                      or bool(anchors_at(e.day)) and i not in anchors_at(e.day)]
        total = len({e.killmail_id for e in assessable})
        count = len({e.killmail_id for e in opposing})
        distinct = len({e.day for e in opposing})
        share = count / total if total else 0.
        incumbent = any(d < min((e.day for e in opposing), default=cutoff) for d in activity_anchors[i])
        hunter = (not incumbent and count >= config.visitor_minimum_events
                  and distinct >= config.visitor_minimum_days and share >= config.visitor_opposing_share)
        return hunter, count, distinct, share

    owner_homes: dict[int, list[HomeLoss]] = defaultdict(list)
    staging_losses: dict[int, list[int]] = defaultdict(list)
    for home in homes:
        owner_homes[home.owner_corporation_id].append(home)
    for home in homes:
        owner = home.owner_corporation_id
        start = home.day - timedelta(days=config.campaign_lookback_days)
        nearby = [h for h in homes if start <= h.day <= home.day]
        # An attacker's own staging loss cannot establish its residential role.
        offensive = hunter_evidence(owner, home.day)[0] or any(h.owner_corporation_id != owner and (
            owner in h.attacker_corporation_ids or home.owner_alliance_id is not None
            and home.owner_alliance_id in h.attacker_alliance_ids)
            for h in nearby if was_established(h.owner_corporation_id, h.day)
            or len([x for x in owner_homes[h.owner_corporation_id] if x.day <= h.day]) >= config.holding_minimum_homes)
        offensive = offensive or any(start <= e.day <= home.day and owner in e.attacker_corporation_ids
            and e.victim_corporation_id in ids and e.victim_corporation_id != owner
            and resident_at(e.victim_corporation_id, start) and not was_established(owner, start)
            for e in fights_by_corp[owner] if not e.victim_is_structure)
        if offensive and (hunter_evidence(owner, home.day)[0] or not was_established(owner, start)):
            staging_losses[owner].append(home.killmail_id)
            continue
        attackers = set(home.attacker_corporation_ids)
        alliances = set(home.attacker_alliance_ids)
        established = {i for i in ids if resident_at(i, home.day) and i not in attackers
                       and not hunter_evidence(i, home.day)[0]}
        own_count = len([h for h in owner_homes[owner] if start <= h.day <= home.day])
        local_attackers = any(j in ids and resident_at(j, start)
                              and not hunter_evidence(j, home.day)[0] for j in attackers)
        if (local_attackers and not was_established(owner, start)
                and own_count < config.holding_minimum_homes
                and not pattern_at(owner, home.day, False, config.structure_support_days)):
            continue  # Unknown enemy infrastructure is not a shared resident home.
        owner_supported = (was_established(owner, home.day) or own_count >= config.holding_minimum_homes
                           or pattern_at(owner, home.day, False, config.structure_support_days)
                           or bool(established - {owner}))
        if not owner_supported:
            continue
        affected = established | {owner}
        defenders = {i for i in ids if was_established(i, home.day) and i not in attackers
                     and not hunter_evidence(i, home.day)[0]
                     and any(start <= e.day <= home.day and not e.victim_is_structure
                             and opposed(i, e, attackers, alliances) for e in fights_by_corp[i])}
        affected |= defenders
        for i in affected:
            # Shared evidence never forwards another corporation's future activity.
            supporting[i][home.day] = "owned_home_loss" if i == owner else "associated_home_loss"
            campaigns = results[i].campaigns
            def connected(c, home=home, affected=affected):
                battle_days = sorted({c.last_loss, home.day} | {
                    e.day for e in fights if c.last_loss <= e.day <= home.day
                    and any(opposed(j, e, c.attackers, c.alliances) for j in affected)
                })
                return all((b - a).days <= config.campaign_gap_days for a, b in pairwise(battle_days))
            campaign = next((c for c in reversed(campaigns)
                             if home.day >= c.last_loss and connected(c)
                             and (home.day - c.first_loss).days <= config.campaign_max_days
                             and (owner in c.owners or bool(attackers & c.attackers) or bool(alliances & c.alliances))), None)
            if campaign is None:
                campaign = CampaignAssessment(home.day, home.day,
                    attribution="direct_owner" if i == owner else "shared_opponents" if i in defenders else "same_system_residency")
                campaigns.append(campaign)
            campaign.last_loss = home.day
            campaign.losses.append(home.killmail_id)
            campaign.owners.add(owner)
            campaign.attackers.update(attackers)
            campaign.alliances.update(alliances)

        # Infrastructure establishment grants the same continuation/return route
        # as activity establishment. Replay only actual days after this home loss.
        for i in affected:
            for day in days[i]:
                if day <= home.day:
                    continue
                recent = days[i][bisect_left(days[i], day - timedelta(days=config.continuation_window_days - 1)):bisect_right(days[i], day)]
                if (len(recent) >= config.continuation_days
                        and (recent[-1] - recent[0]).days >= config.continuation_span_days):
                    supporting[i][day] = "activity"

    # Suppress repeated hunters, preserving ownership and incumbent defenders.
    for i in ids:
        visitor, opposing_count, opposing_days, share = hunter_evidence(i, as_of)
        if visitor:
            supporting[i].clear()
        result = results[i]
        result.last_activity = max(days[i], default=None)
        for day, kind in sorted(supporting[i].items()):
            if result.episodes and quiet_supported(result.episodes[-1].last_supported, day):
                old = result.episodes[-1]
                old.status = "likely_moved_out"
                old.departure_detected = departure_date(old.last_supported, day)
            if not result.episodes or result.episodes[-1].status != "resident":
                result.episodes.append(Episode(day, day, evidence_kind=kind))
            else:
                result.episodes[-1].last_supported = day
        result.last_supported = last_support(i, as_of)
        last = result.last_supported
        enough_coverage = last is not None and quiet_supported(last, as_of)
        if last is not None:
            gap = (as_of - last).days
            result.status = "resident" if gap <= config.resident_recency_days else "potential_resident"
            if enough_coverage:
                result.status = "likely_moved_out"
                result.episodes[-1].status = "likely_moved_out"
                result.episodes[-1].departure_detected = departure_date(last, as_of)
        elif not visitor and pattern_at(i, as_of, False):
            result.status = "potential_resident"
        for campaign in result.campaigns:
            after = sorted(d for d, kind in supporting[i].items() if d > campaign.last_loss and kind == "activity")
            recovery = [d for d in after if any(
                config.continuation_span_days <= (d - other).days < config.continuation_window_days
                for other in days[i] if campaign.last_loss < other < d)]
            later_home = any(d > campaign.last_loss and kind != "activity" for d, kind in supporting[i].items())
            detected = departure_date(campaign.last_loss, recovery[0] if recovery else as_of)
            if recovery and detected is None:
                campaign.status = "residency_maintained"
            elif not later_home and detected is not None:
                campaign.status = "likely_evicted"
                for episode in result.episodes:
                    if episode.first_supported <= campaign.last_loss <= episode.last_supported and episode.status != "resident":
                        episode.status = "likely_evicted"
                if result.status == "likely_moved_out":
                    result.status = "likely_evicted"
        ds = [d for d in days[i] if (as_of - d).days < config.activity_window_days]
        result.evidence = {
            "algorithm": config.version, "parameters": asdict(config),
            "active_days": len(ds), "active_weeks": _weeks(ds),
            "year_active_days": len(days[i]), "year_active_weeks": _weeks(days[i]),
            "unique_pilots": len({p for r in rows[i] for p in r.active_pilot_ids}),
            "local_losses": sum(max(0, r.losses - r.structure_losses) for r in rows[i]
                                if (as_of - r.day).days < config.activity_window_days),
            "max_inactive_gap_days": max(((b - a).days - 1 for a, b in zip(days[i], days[i][1:])), default=0),
            "active_days_last_14": sum((as_of - d).days < 14 for d in days[i]),
            "pilot_classification_weight": 0,
            "last_direct_activity": str(result.last_activity) if result.last_activity else None,
            "last_supporting_evidence": str(last) if last else None,
            "departure_coverage_sufficient": enough_coverage,
            "visitor_filter_applied": visitor, "opposing_events": opposing_count,
            "opposing_days": opposing_days, "opposing_share": round(share, 4),
            "structure_supported": any(k != "activity" for k in supporting[i].values()),
            "confidence_is_probability": False,
            "attacker_staging_loss_ids": staging_losses[i],
        }
    return results
