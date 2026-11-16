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

from app.residency.affiliations import AllianceObservation, ObservedAlliances
from app.residency.scoring import CorporationDailyActivity, SystemEligibility


@dataclass(frozen=True)
class EpisodeConfig:
    version: str = "corp-residency-v16"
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
    continuation_span_days: int = 6
    continuation_dense_days: int = 3
    recovery_window_days: int = 30
    recovery_days: int = 2
    recovery_weeks: int = 2
    recovery_span_days: int = 14
    resident_recency_days: int = 60
    departure_days: int = 90
    eviction_inactivity_days: int = 60
    minimum_coverage_ratio: float = .9
    campaign_lookback_days: int = 30
    association_window_days: int = 30
    campaign_gap_days: int = 14
    campaign_max_days: int = 90
    campaign_attacker_minimum_events: int = 5
    campaign_attacker_minimum_days: int = 3
    campaign_attacker_minimum_homes: int = 1
    structure_support_days: int = 180
    holding_minimum_homes: int = 2
    visitor_window_days: int = 90
    visitor_minimum_events: int = 5
    visitor_minimum_days: int = 3
    visitor_opposing_share: float = .7
    alliance_evidence_days: int = 90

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
    window_limited: bool = False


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
    detected_at: date | None = None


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
    affiliations: Iterable[AllianceObservation] = (),
) -> dict[int, CorporationAssessment]:
    """Infer one system using facts known by as_of, including per-entity returns.

    Coverage is archive completion, not event publication. Combat and ownership
    associations are bounded to an operation; no identity/alliance API is used.
    """
    first = history_start or as_of - timedelta(days=config.history_days - 1)
    if first > as_of:
        raise ValueError("history_start must not follow as_of")
    coverage = sorted({d for d in covered_dates if first <= d <= as_of})
    memberships = ObservedAlliances((row for row in affiliations if first <= row[1] <= as_of),
                                   max_age_days=config.alliance_evidence_days)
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
    residential_days = dict(days)
    supporting: dict[int, dict[date, str]] = {i: {} for i in ids}

    @cache
    def inactivity_date(start: date, end: date, minimum_days: int) -> date | None:
        # A conclusion already supported on an earlier date cannot be undone by
        # later missing archives. Record the first defensible detection date.
        earliest = start + timedelta(days=minimum_days)
        for ordinal in range(earliest.toordinal(), end.toordinal() + 1):
            day = date.fromordinal(ordinal)
            count = bisect_right(coverage, day) - bisect_right(coverage, start)
            if count / (day - start).days >= config.minimum_coverage_ratio:
                return day
        return None

    def departure_date(start: date, end: date) -> date | None:
        return inactivity_date(start, end, config.departure_days)

    def quiet_supported(start: date, end: date) -> bool:
        return departure_date(start, end) is not None

    def pattern_at(i: int, day: date, resident: bool = True, window: int | None = None) -> bool:
        ds = residential_days[i]
        ds = ds[bisect_left(ds, day - timedelta(days=(window or config.activity_window_days) - 1)):bisect_right(ds, day)]
        return _pattern(ds, config.resident_days if resident else config.potential_days,
                        config.resident_weeks if resident else config.potential_weeks,
                        config.resident_span_days if resident else config.potential_span_days)

    def continuing_at(ds: list[date], day: date) -> bool:
        recent = ds[bisect_left(ds, day - timedelta(days=config.continuation_window_days - 1)):bisect_right(ds, day)]
        return (len(recent) >= config.continuation_dense_days or
                len(recent) >= config.continuation_days and
                (recent[-1] - recent[0]).days >= config.continuation_span_days)

    def recovery_dates(i: int, campaign: CampaignAssessment, end: date) -> list[date]:
        eligible = []
        recovered = []
        for day in residential_days[i]:
            if not campaign.last_loss < day <= end:
                continue
            events = [e for e in fights_by_corp[i] if e.day == day and not e.victim_is_structure]
            campaign_only = (events and all(opposed(i, e, campaign.attackers, campaign.alliances) for e in events))
            if day <= campaign.last_loss + timedelta(days=config.campaign_gap_days) and campaign_only:
                continue
            eligible.append(day)
            recent = eligible[bisect_left(eligible, day-timedelta(days=config.recovery_window_days-1)):]
            if _pattern(recent, config.recovery_days, config.recovery_weeks, config.recovery_span_days):
                recovered.append(day)
        return recovered

    def activity_support(ds: list[date]) -> dict[date, str]:
        supported = {}
        prior = None
        for day in ds:
            window = ds[bisect_left(ds, day - timedelta(days=config.activity_window_days - 1)):bisect_right(ds, day)]
            # Prior establishment permits a shorter return pattern. Episode
            # separation is still decided by covered departure evidence below.
            continuing = prior is not None
            if ((_pattern(window, config.resident_days, config.resident_weeks, config.resident_span_days) or continuing)
                    and continuing_at(ds, day)):
                supported[day] = "activity"
                prior = day
        return supported

    # Provisional patterns identify chronological local anchors. Repeated hostile
    # activity is removed below before these patterns can establish residency.
    for i in ids:
        supporting[i] = activity_support(days[i])

    def last_support(i: int, day: date) -> date | None:
        return max((d for d in supporting[i] if d <= day), default=None)

    def was_established(i: int, day: date) -> bool:
        return any(d <= day and kind != "ownership_only_home_loss" for d, kind in supporting[i].items())

    def resident_at(i: int, day: date) -> bool:
        last = max((d for d, kind in supporting[i].items()
                    if d <= day and kind != "ownership_only_home_loss"), default=None)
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

    def attacking_members(home: HomeLoss, corporations: Iterable[int]) -> set[int]:
        return {i for i in corporations if i in home.attacker_corporation_ids
                or memberships.at(i, home.day) is not None
                and memberships.at(i, home.day) in home.attacker_alliance_ids}

    def attacking_local_alliances(home: HomeLoss, corporations: Iterable[int]) -> set[int]:
        return {a for i in corporations if (a := memberships.at(i, home.day)) is not None
                and a in home.attacker_alliance_ids and a != home.owner_alliance_id}

    def activity_locals_today() -> set[int]:
        return {i for i in ids if (last := max(activity_support(residential_days[i]), default=None)) is not None
                and (as_of - last).days < config.departure_days}

    def ambiguous_local_opposition(home: HomeLoss, current_locals: set[int]) -> set[int]:
        # Today's validated local context can withhold an unsupported older
        # ownership suggestion. It does not backdate anyone's establishment.
        # Later local confirmation can withhold a weak single-owner suggestion,
        # but cannot erase independently supported earlier infrastructure.
        own_homes = [h for h in homes if h.owner_corporation_id == home.owner_corporation_id
                     and home.day-timedelta(days=config.campaign_lookback_days) <= h.day
                     <= home.day+timedelta(days=config.campaign_gap_days)]
        if len(own_homes) >= config.holding_minimum_homes:
            return set()
        found = set()
        for i in current_locals:
            alliance = memberships.at(i, home.day)
            if (alliance is None or alliance not in home.attacker_alliance_ids
                    or alliance == home.owner_alliance_id or memberships.at(i, as_of) != alliance):
                continue
            earlier_local = [d for d in residential_days[i] if d < home.day and memberships.at(i, d) == alliance]
            # Earlier owner presence may describe a real takeover. A group's
            # later success cannot erase the displaced owner's evidence.
            if earlier_local and not any(d < min(earlier_local) for d in residential_days[home.owner_corporation_id]):
                found.add(alliance)
        return found

    # Ownership-supported incumbents must be identifiable before later ship
    # combat is filtered. Apply the same local-attacker/staging checks before
    # allowing homes to contribute an anchor; later losses cannot backdate it.
    def seed_home_anchors(excluded: dict[int, set[date]]) -> dict[int, set[date]]:
        accepted: dict[int, set[date]] = defaultdict(set)
        current_locals = activity_locals_today()
        for home in homes:
            owner = home.owner_corporation_id
            if home.day in excluded.get(owner, set()):
                continue
            start = home.day - timedelta(days=config.campaign_lookback_days)
            attackers = set(home.attacker_corporation_ids)
            locals_at_loss = anchors_at(home.day)
            conflict_start = min([home.day] + [e.day for e in fights_by_corp[owner]
                if start <= e.day <= home.day and not e.victim_is_structure
                and opposed(owner, e, attackers, set(home.attacker_alliance_ids))])
            opposing_dates = {e.day for e in fights_by_corp[owner] if not e.victim_is_structure
                and opposed(owner, e, set(anchors_at(e.day)) - {owner}, set())}
            independent = activity_support([d for d in residential_days[owner]
                                            if d < conflict_start and d not in opposing_dates])
            prior = bool(independent) or any(d < conflict_start for d in accepted[owner])
            if not prior and (locals_at_loss & attackers
                    or attacking_local_alliances(home, locals_at_loss)
                    or ambiguous_local_opposition(home, current_locals)):
                continue
            offensive = any(h.owner_corporation_id != owner and (
                owner in h.attacker_corporation_ids or home.owner_alliance_id is not None
                and home.owner_alliance_id in h.attacker_alliance_ids)
                and h.owner_corporation_id in anchors_at(h.day)
                for h in homes if start <= h.day <= home.day)
            if offensive and not prior:
                continue
            count = sum(h.owner_corporation_id == owner and start <= h.day <= home.day for h in homes)
            recent_locals = {i for i in locals_at_loss if any(
                home.day - timedelta(days=config.association_window_days - 1) <= d <= home.day
                for d in residential_days[i])}
            if prior or count >= config.holding_minimum_homes or (recent_locals - attacking_members(home, recent_locals) - {owner}):
                accepted[owner].add(home.day)
                activity_anchors[owner] = tuple(sorted(set(activity_anchors[owner]) | {home.day}))
                anchors_at.cache_clear()
        return accepted

    home_anchors = seed_home_anchors({})

    @cache
    def opposition_history(i: int):
        involved = {e.killmail_id: e for e in fights_by_corp[i] if not e.victim_is_structure}
        assessable, opposing = [], []
        for event in involved.values():
            anchors = anchors_at(event.day) - {i}
            if anchors:
                assessable.append(event)
            opponents = set(event.attacker_corporation_ids) if event.victim_corporation_id == i else {event.victim_corporation_id}
            if opponents & anchors:
                opposing.append(event)
        return assessable, opposing

    @cache
    def attacker_campaigns(i: int, rejected: tuple[date, ...]) -> tuple[tuple[date, date, tuple[int, ...]], ...]:
        attacks = [h for h in homes if i in h.attacker_corporation_ids]
        groups: list[list[HomeLoss]] = []
        for home in attacks:
            if (not groups or (home.day-groups[-1][-1].day).days > config.campaign_gap_days
                    or (home.day-groups[-1][0].day).days > config.campaign_max_days):
                groups.append([])
            groups[-1].append(home)
        _, opposition = opposition_history(i)
        windows = []
        for group in groups:
            start = group[0].day-timedelta(days=config.campaign_lookback_days)
            end = min(as_of, group[-1].day+timedelta(days=config.campaign_gap_days))
            hostile = [e for e in opposition if start <= e.day <= end]
            hostile_days = {e.day for e in hostile} | {h.day for h in group}
            if (len(group) < config.campaign_attacker_minimum_homes
                    or len(hostile) < config.campaign_attacker_minimum_events
                    or len(hostile_days) < config.campaign_attacker_minimum_days):
                continue
            conflict = min(hostile_days)
            # Reject earlier qualifying hunting, not every isolated clash.
            independent = activity_support([d for d in days[i] if d < conflict and d not in rejected])
            prior = max(set(independent) | {d for d in home_anchors[i] if d < conflict}, default=None)
            if prior is not None and (conflict-prior).days < config.departure_days:
                continue
            windows.append((start, end, tuple(h.killmail_id for h in group)))
        return tuple(windows)

    @cache
    def hunter_evidence(i: int, cutoff: date):
        assessable_history, opposing_history = opposition_history(i)
        all_opposing = [e for e in opposing_history if e.day <= cutoff]
        start = cutoff - timedelta(days=config.visitor_window_days - 1)
        opposing = [e for e in all_opposing if e.day >= start]
        # Earlier events with no identifiable local resident are unassessable,
        # not evidence of independence. This matters at the retained-year edge.
        assessable = [e for e in assessable_history if start <= e.day <= cutoff]
        total = len({e.killmail_id for e in assessable})
        count = len({e.killmail_id for e in opposing})
        distinct = len({e.day for e in opposing})
        share = count / total if total else 0.
        qualifies = (count >= config.visitor_minimum_events
                     and distinct >= config.visitor_minimum_days and share >= config.visitor_opposing_share)
        if not qualifies:
            return False, count, distinct, share
        # A raw activity threshold is not an incumbent exemption: those very
        # fights may have created it. Require independent establishment before
        # the current sequence of hostility, with no covered departure-sized gap.
        opposition_days = sorted({e.day for e in all_opposing})
        conflict_start = opposition_days[0] if opposition_days else cutoff
        for a, b in pairwise(opposition_days):
            if (b - a).days >= config.visitor_window_days:
                conflict_start = b
        # An isolated early clash is not the start of sustained hostility. Find
        # the first actual date the full repeated-opposition test became true.
        for candidate in opposition_days:
            if candidate < conflict_start:
                continue
            lower = candidate - timedelta(days=config.visitor_window_days - 1)
            os = [e for e in all_opposing if lower <= e.day <= candidate]
            assessed = [e for e in assessable_history if lower <= e.day <= candidate]
            if (len(os) >= config.visitor_minimum_events
                    and len({e.day for e in os}) >= config.visitor_minimum_days
                    and len(os) / max(1, len(assessed)) >= config.visitor_opposing_share):
                conflict_start = candidate
                break
        opposing_dates = set(opposition_days)
        independent = activity_support([d for d in days[i]
                                        if d < conflict_start and d not in opposing_dates])
        prior = max(set(independent) | {d for d in home_anchors[i] if d < conflict_start}, default=None)
        incumbent = prior is not None and (conflict_start - prior).days < config.departure_days
        hunter = not incumbent
        return hunter, count, distinct, share

    # Evaluate opposition at its actual dates, not only today's cutoff. Otherwise
    # an expired hostile window would resurrect the visitor's old "residency".
    blocked_days: dict[int, set[date]] = {}
    campaign_blocked_days: dict[int, set[date]] = {}
    campaign_windows: dict[int, tuple] = {}
    ambiguous: set[int] = set()
    ambiguous_days: dict[int, set[date]] = defaultdict(set)
    ambiguous_homes: dict[int, set[date]] = defaultdict(set)
    states, block_states, seen = [], [], {}
    ordered_ids = sorted(ids)
    def anchor_state():
        return tuple((i, activity_anchors[i], tuple(sorted(home_anchors[i]))) for i in ordered_ids)

    while True:
        state = anchor_state()
        if state in seen:
            # Mutually dependent claims without an independent residential
            # anchor have no unique conclusion. Suppress the ambiguous claims
            # together, rather than choosing a winner by corporation ID.
            cycle = states[seen[state]:]
            cycle_blocks = block_states[seen[state]:] + [blocked_days]
            for n, i in enumerate(ordered_ids):
                if len({snapshot[n] for snapshot in cycle}) <= 1:
                    continue
                ambiguous.add(i)
                for snapshot in cycle_blocks:
                    ambiguous_days[i].update(snapshot.get(i, set()))
                home_sets = [set(snapshot[n][2]) for snapshot in cycle]
                ambiguous_homes[i].update(set.union(*home_sets) - set.intersection(*home_sets))
            activity_anchors = {i: tuple(d for d in activity_anchors[i]
                if d not in ambiguous_days[i] and d not in ambiguous_homes[i]) for i in ids}
            home_anchors = defaultdict(set, {i: ds - ambiguous_homes[i] for i, ds in home_anchors.items()})
            states, block_states, seen = [], [], {}
            anchors_at.cache_clear()
            opposition_history.cache_clear()
            hunter_evidence.cache_clear()
            attacker_campaigns.cache_clear()
            continue
        seen[state] = len(states)
        states.append(state)
        block_states.append({i: set(ds) for i, ds in blocked_days.items()})
        # Each round sees one immutable snapshot. Re-evaluate dependencies when
        # a provisional hunter is rejected: fighting it is not fighting a local.
        for i in ordered_ids:
            blocked = set(ambiguous_days[i])
            checkpoints = {e.day for e in fights_by_corp[i] if not e.victim_is_structure} | {as_of}
            for cutoff in sorted(checkpoints):
                if hunter_evidence(i, cutoff)[0]:
                    start = cutoff - timedelta(days=config.visitor_window_days - 1)
                    blocked.update(d for d in days[i] if start <= d <= cutoff)
            campaign_windows[i] = attacker_campaigns(i, tuple(sorted(blocked)))
            campaign_blocked_days[i] = {d for start, end, _ in campaign_windows[i]
                                        for d in days[i] if start <= d <= end}
            blocked.update(campaign_blocked_days[i])
            blocked_days[i] = blocked
            residential_days[i] = [d for d in days[i] if d not in blocked]
            supporting[i] = activity_support(residential_days[i])
        activity_anchors = {i: tuple(sorted(supporting[i])) for i in ids}
        anchors_at.cache_clear()
        home_anchors = seed_home_anchors(ambiguous_homes)
        opposition_history.cache_clear()
        hunter_evidence.cache_clear()
        attacker_campaigns.cache_clear()
        if anchor_state() == state:
            break

    owner_homes: dict[int, list[HomeLoss]] = defaultdict(list)
    staging_losses: dict[int, list[int]] = defaultdict(list)
    excluded_homes: dict[int, dict[int, str]] = defaultdict(dict)
    excluded_associations: dict[int, dict[int, str]] = defaultdict(dict)
    excluded_context: dict[int, dict[int, dict]] = defaultdict(dict)
    ownership_only: set[int] = set()
    current_locals = activity_locals_today()
    for home in homes:
        owner_homes[home.owner_corporation_id].append(home)
    for home in homes:
        owner = home.owner_corporation_id
        start = home.day - timedelta(days=config.campaign_lookback_days)
        nearby = [h for h in homes if start <= h.day <= home.day]
        local_attackers = any(j in ids and resident_at(j, home.day)
                              and not hunter_evidence(j, home.day)[0]
                              for j in home.attacker_corporation_ids)
        local_corporations = {j for j in ids if resident_at(j, home.day) and not hunter_evidence(j, home.day)[0]}
        local_alliances = attacking_local_alliances(home, local_corporations)
        ambiguous_alliances = ambiguous_local_opposition(home, current_locals)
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
            excluded_homes[owner][home.killmail_id] = "attacker_staging"
            continue
        conflict_start = min([home.day] + [e.day for e in fights_by_corp[owner]
            if start <= e.day <= home.day and not e.victim_is_structure
            and opposed(owner, e, set(home.attacker_corporation_ids), set(home.attacker_alliance_ids))])
        if (local_attackers or local_alliances or ambiguous_alliances) and not was_established(owner, conflict_start - timedelta(days=1)):
            reason = ("destroyed_by_established_residents" if local_attackers else
                      "destroyed_by_resident_alliance" if local_alliances else
                      "unconfirmed_owner_opposed_local_alliance")
            excluded_homes[owner][home.killmail_id] = reason
            excluded_context[owner][home.killmail_id] = {
                "resident_alliance_ids": sorted(local_alliances | ambiguous_alliances),
                "local_established_at_loss": bool(local_attackers or local_alliances),
                "evidence_as_of": str(as_of), "affiliation_source": "dated_combat_observations"}
            continue
        attackers = set(home.attacker_corporation_ids)
        alliances = set(home.attacker_alliance_ids)
        attacking_corporations = attacking_members(home, ids)
        established = {i for i in ids if resident_at(i, home.day) and i not in attacking_corporations
                       and not hunter_evidence(i, home.day)[0]}
        recent_residents = {i for i in established if any(
            home.day - timedelta(days=config.association_window_days - 1) <= d <= home.day
            for d in residential_days[i])}
        defenders = {i for i in ids if was_established(i, home.day) and i not in attacking_corporations
                     and not hunter_evidence(i, home.day)[0]
                     and any(start <= e.day <= home.day and not e.victim_is_structure
                             and opposed(i, e, attackers, alliances) for e in fights_by_corp[i])}
        own_count = len([h for h in owner_homes[owner] if start <= h.day <= home.day])
        owner_supported = (was_established(owner, home.day) or own_count >= config.holding_minimum_homes
                           or pattern_at(owner, home.day, False, config.structure_support_days)
                           or bool((recent_residents | defenders) - {owner}))
        affected = recent_residents | defenders | {owner}
        for i in established - affected:
            excluded_associations[i][home.killmail_id] = "no_recent_activity_or_defense_link"
        if not owner_supported:
            # A quiet single-home farm need not have combat or a second home.
            # Mature only its own weaker ownership inference; it cannot seed
            # co-residents or clear the earlier side/attacker exclusions.
            provisional = CampaignAssessment(home.day, home.day, attackers=attackers, alliances=alliances)
            resumed = recovery_dates(owner, provisional, as_of)
            quiet_end = min(resumed+[as_of+timedelta(days=1)])-timedelta(days=1)
            if inactivity_date(home.day, quiet_end, config.eviction_inactivity_days) is None:
                continue
            affected = {owner}
            ownership_only.add(owner)
        for i in affected:
            # Shared evidence never forwards another corporation's future activity.
            supporting[i][home.day] = ("ownership_only_home_loss" if not owner_supported else
                                      "owned_home_loss" if i == owner else "associated_home_loss")
            campaigns = results[i].campaigns
            def connected(c, home=home, affected=affected):
                # Campaign connectivity is individual. An active associate can
                # bridge fights while this owner has already been evicted.
                recovered = recovery_dates(i, c, home.day)
                renewed_homes = [d for d, kind in supporting[i].items()
                                 if c.last_loss < d < home.day and kind != "activity"]
                cutoff = min(recovered + renewed_homes + [home.day]) - timedelta(days=1)
                if inactivity_date(c.last_loss, cutoff, config.eviction_inactivity_days) is not None:
                    return False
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
                    attribution="direct_owner" if i == owner else "shared_opponents" if i in defenders else "recent_same_system_residency")
                campaigns.append(campaign)
            campaign.last_loss = home.day
            campaign.losses.append(home.killmail_id)
            campaign.owners.add(owner)
            campaign.attackers.update(attackers)
            campaign.alliances.update(alliances)

        # Infrastructure establishment grants the same continuation/return route
        # as activity establishment. Replay only actual days after this home loss.
        for i in affected if owner_supported else ():
            for day in residential_days[i]:
                if day <= home.day:
                    continue
                if continuing_at(residential_days[i], day):
                    supporting[i][day] = "activity"

    # Suppress repeated hunters, preserving ownership and incumbent defenders.
    for i in ids:
        visitor, opposing_count, opposing_days, share = hunter_evidence(i, as_of)
        result = results[i]
        result.last_activity = max(days[i], default=None)
        # Resolve each campaign before constructing episodes. A 60-day eviction
        # can close an episode before the ordinary 90-day departure deadline;
        # later recovery must open a new period without undoing that eviction.
        for campaign in result.campaigns:
            recovery = recovery_dates(i, campaign, as_of)
            later_homes = [d for d, kind in supporting[i].items()
                           if d > campaign.last_loss and kind != "activity"]
            resumed = min(recovery + later_homes, default=None)
            quiet_end = resumed - timedelta(days=1) if resumed is not None else as_of
            campaign.detected_at = inactivity_date(campaign.last_loss, quiet_end, config.eviction_inactivity_days)
            if campaign.detected_at is not None:
                campaign.status = "likely_evicted"
            elif recovery:
                campaign.status = "residency_maintained"

        def eviction_for(episode: Episode, cutoff: date) -> date | None:
            return min((c.detected_at for c in result.campaigns
                        if c.detected_at is not None and c.detected_at <= cutoff
                        and episode.first_supported <= c.last_loss <= episode.last_supported), default=None)

        for day, kind in sorted(supporting[i].items()):
            if result.episodes and (quiet_supported(result.episodes[-1].last_supported, day)
                                    or eviction_for(result.episodes[-1], day) is not None):
                old = result.episodes[-1]
                evicted = eviction_for(old, day)
                old.status = "likely_evicted" if evicted is not None else "likely_moved_out"
                old.departure_detected = evicted or departure_date(old.last_supported, day)
            if not result.episodes or result.episodes[-1].status != "resident":
                result.episodes.append(Episode(
                    day, day, evidence_kind=kind,
                    window_limited=not result.episodes and first in days[i],
                ))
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
            evicted = eviction_for(result.episodes[-1], as_of)
            if evicted is not None:
                result.status = "likely_evicted"
                result.episodes[-1].status = "likely_evicted"
                result.episodes[-1].departure_detected = evicted
        elif not visitor and pattern_at(i, as_of, False):
            result.status = "potential_resident"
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
            "opposition_window_start": str(as_of - timedelta(days=config.visitor_window_days - 1)),
            "opposition_window_end": str(as_of),
            "opposition_excluded_activity_days": sorted(map(str, blocked_days[i])),
            "campaign_excluded_activity_days": sorted(map(str, campaign_blocked_days.get(i, ()))),
            "attacker_campaigns": [{"start": str(start), "end": str(end), "home_loss_ids": list(loss_ids)}
                                  for start, end, loss_ids in campaign_windows.get(i, ())],
            "residency_conflict_ambiguous": i in ambiguous,
            "structure_supported": any(k != "activity" for k in supporting[i].values()),
            "ownership_only_eviction": i in ownership_only and not activity_support(residential_days[i]),
            "confidence_is_probability": False,
            "attacker_staging_loss_ids": staging_losses[i],
            "excluded_home_losses": excluded_homes[i],
            "excluded_home_associations": excluded_associations[i],
            "excluded_home_context": excluded_context[i],
        }
    return results
