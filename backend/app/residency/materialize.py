"""Materialize versioned corporation residency scores from daily aggregates."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from psycopg2.extensions import connection as Connection
from psycopg2.extras import execute_values

from app.history.ruleset_pointer import resolve_ruleset_id
from app.residency.scoring import (
    DEFAULT_RESIDENCY_CONFIG,
    ConflictEvidence,
    CorporationDailyActivity,
    EvictionEvidence,
    ResidencyDisposition,
    ResidencyScoringConfig,
    SystemEligibility,
    score_corporation_system,
)


@dataclass(frozen=True)
class MaterializationResult:
    as_of: date
    config_version: str
    written_scores: int


def refresh_corporation_residency_scores(
    connection: Connection,
    *,
    as_of: date | None = None,
    config: ResidencyScoringConfig | None = None,
    computed_at: datetime | None = None,
    ruleset_id: str | None = None,
    commit: bool = True,
) -> MaterializationResult:
    """Replace one configuration's public score snapshot atomically.

    Daily aggregates enforce J-space and player-corporation boundaries for
    scoring. Public participant rows are consulted only after base scoring to
    identify repeated candidate-versus-established-resident combat; private
    Follow data is never consulted.
    """
    ruleset_id = resolve_ruleset_id(connection, ruleset_id)
    from app.residency.episode_store import lock_projection
    lock_projection(connection,ruleset_id)
    if config is None:
        from app.residency.episode_store import (
            refresh_episode_projection,
            uses_episode_model,
        )
        if uses_episode_model(connection, ruleset_id):
            return refresh_episode_projection(connection, as_of=as_of, ruleset_id=ruleset_id, commit=commit)
        config = DEFAULT_RESIDENCY_CONFIG
    with connection.cursor() as cursor:
        if as_of is None:
            cursor.execute("SELECT max(day) FROM corp_system_daily")
            row = cursor.fetchone()
            if row is None or row[0] is None:
                raise ValueError("no corporation daily aggregates are available")
            as_of = row[0]
        first_day = as_of.fromordinal(as_of.toordinal() - config.window_days + 1)
        cursor.execute(
            """SELECT activity.corporation_id,activity.solar_system_id,activity.day,
                      activity.kills,activity.losses,activity.utility_losses,
                      activity.pod_losses,activity.ratting_losses,
                      activity.structure_losses,activity.encounters,
                      activity.active_pilot_ids,
                      system.residency_inference_allowed,
                      system.can_anchor_structures,system.has_npc_stations
               FROM corp_system_daily AS activity
               JOIN wormhole_systems AS system USING(solar_system_id)
               WHERE activity.day BETWEEN %s AND %s
               ORDER BY activity.corporation_id,activity.day,activity.solar_system_id""",
            (first_day, as_of),
        )
        activities_by_corporation: dict[int, list[CorporationDailyActivity]] = (
            defaultdict(list)
        )
        eligibility_by_system: dict[int, SystemEligibility] = {}
        for row in cursor:
            corporation_id, system_id = row[:2]
            activities_by_corporation[corporation_id].append(
                CorporationDailyActivity(
                    corporation_id=corporation_id,
                    solar_system_id=system_id,
                    day=row[2],
                    kills=row[3],
                    losses=row[4],
                    utility_losses=row[5],
                    pod_losses=row[6],
                    ratting_losses=row[7],
                    structure_losses=row[8],
                    encounters=row[9],
                    active_pilot_ids=tuple(row[10]),
                )
            )
            eligibility_by_system[system_id] = SystemEligibility(
                solar_system_id=system_id,
                residency_inference_allowed=row[11],
                can_anchor_structures=row[12],
                has_npc_stations=row[13],
            )
        cursor.execute(
            """SELECT solar_system_id,count(DISTINCT day)
               FROM data_coverage_daily
               WHERE day BETWEEN %s AND %s
                 AND (everef_imported OR zkill_reconciled OR r2z2_count > 0)
               GROUP BY solar_system_id""",
            (first_day, as_of),
        )
        coverage_by_system = dict(cursor.fetchall())
        eviction_by_candidate = _load_latest_eviction_evidence(cursor, ruleset_id)

        base_scores: dict[tuple[int, int], Any] = {}
        for corporation_id, activities in activities_by_corporation.items():
            for system_id in sorted(
                {activity.solar_system_id for activity in activities}
            ):
                score = score_corporation_system(
                    corporation_id=corporation_id,
                    solar_system_id=system_id,
                    activities=activities,
                    eligibility=eligibility_by_system[system_id],
                    covered_days=coverage_by_system.get(system_id, 0),
                    as_of=as_of,
                    config=config,
                    eviction_evidence=eviction_by_candidate.get(
                        (corporation_id, system_id)
                    ),
                )
                base_scores[(corporation_id, system_id)] = score
        established_residents = {
            pair for pair, score in base_scores.items()
            if score.disposition is ResidencyDisposition.RESIDENT_CANDIDATE
            and score.feature_breakdown["active_days"] >= config.conflict_filter_established_minimum_active_days
            and score.feature_breakdown["active_weeks"] >= config.conflict_filter_established_minimum_active_weeks
        }
        conflict_candidates = {
            pair for pair, score in base_scores.items()
            if score.disposition in (
                ResidencyDisposition.RESIDENT_CANDIDATE,
                ResidencyDisposition.POTENTIAL_RESIDENT,
            )
            and pair not in established_residents
        }
        conflict_by_candidate = _load_potential_conflicts(
            cursor,
            residents=established_residents,
            potentials=conflict_candidates,
            first_day=first_day,
            as_of=as_of,
            conflict_window_days=config.conflict_filter_window_days,
        )
        rows: list[tuple[Any, ...]] = []
        for (corporation_id, system_id), base_score in base_scores.items():
            score = base_score
            if (corporation_id, system_id) in conflict_candidates:
                score = score_corporation_system(
                    corporation_id=corporation_id,
                    solar_system_id=system_id,
                    activities=activities_by_corporation[corporation_id],
                    eligibility=eligibility_by_system[system_id],
                    covered_days=coverage_by_system.get(system_id, 0),
                    as_of=as_of,
                    config=config,
                    conflict_evidence=conflict_by_candidate.get(
                        (corporation_id, system_id)
                    ),
                    eviction_evidence=eviction_by_candidate.get(
                        (corporation_id, system_id)
                    ),
                )
            rows.append(
                (
                    score.corporation_id,
                    score.solar_system_id,
                    score.config_version,
                    score.score,
                    score.confidence,
                    0.0,  # Retained legacy column; v2 never calculates concentration.
                    json.dumps(
                        {
                            "disposition": score.disposition,
                            "feature_contributions": score.feature_breakdown,
                            "evidence": score.evidence,
                            "as_of": as_of.isoformat(),
                        }
                    ),
                    computed_at,
                    ruleset_id,
                )
            )
        cursor.execute(
            "DELETE FROM corp_residency_scores WHERE config_version=%s AND ruleset_id=%s",
            (config.version, ruleset_id),
        )
        if rows:
            execute_values(
                cursor,
                """INSERT INTO corp_residency_scores
                   (corporation_id,solar_system_id,config_version,score,confidence,
                    system_concentration_ratio,feature_breakdown,computed_at,ruleset_id)
                   VALUES %s""",
                rows,
                template="(%s,%s,%s,%s,%s,%s,%s::jsonb,COALESCE(%s,now()),%s)",
                page_size=500,
            )
    if commit:
        connection.commit()
    return MaterializationResult(as_of, config.version, len(rows))


def _load_latest_eviction_evidence(
    cursor: Any,
    ruleset_id: str,
) -> dict[tuple[int, int], EvictionEvidence]:
    """Load only the latest permanent public assessment for each candidate.

    A confirmed ``likely_evicted`` result suppresses current residency in the
    pure scorer. All other states remain evidence only because a structure loss
    or incomplete assessment must never erase a current-residency inference.
    """
    cursor.execute(
        """SELECT DISTINCT ON (affected_corporation_id,solar_system_id)
                  event_id,affected_corporation_id,solar_system_id,status,confidence,
                  first_loss_at,last_loss_at,last_assessed_at
             FROM eviction_events
             WHERE affected_corporation_id IS NOT NULL AND ruleset_id=%s
             ORDER BY affected_corporation_id,solar_system_id,
                      last_assessed_at DESC NULLS LAST,last_loss_at DESC,event_id DESC""",
        (ruleset_id,),
    )
    return {
        (row[1], row[2]): EvictionEvidence(
            status=row[3], confidence=float(row[4]), event_id=str(row[0]),
            first_loss_at=row[5].date() if row[5] else None,
            last_loss_at=row[6].date() if row[6] else None,
            last_assessed_at=row[7].date() if row[7] else None,
        )
        for row in cursor.fetchall()
    }


def _load_potential_conflicts(
    cursor: Any,
    *,
    residents: set[tuple[int, int]],
    potentials: set[tuple[int, int]],
    first_day: date,
    as_of: date,
    conflict_window_days: int,
) -> dict[tuple[int, int], ConflictEvidence]:
    """Return de-duplicated candidate-vs-established-resident combat facts."""
    if not residents or not potentials:
        return {}
    cursor.execute(
        """CREATE TEMP TABLE materialize_residents
             (corporation_id BIGINT, solar_system_id INTEGER) ON COMMIT DROP"""
    )
    cursor.execute(
        """CREATE TEMP TABLE materialize_potentials
             (corporation_id BIGINT, solar_system_id INTEGER) ON COMMIT DROP"""
    )
    execute_values(
        cursor,
        "INSERT INTO materialize_residents(corporation_id,solar_system_id) VALUES %s",
        sorted(residents),
    )
    execute_values(
        cursor,
        "INSERT INTO materialize_potentials(corporation_id,solar_system_id) VALUES %s",
        sorted(potentials),
    )
    cursor.execute(
        """WITH opposing_events AS (
                 SELECT DISTINCT killmail.solar_system_id,
                        potential.corporation_id AS candidate_corporation_id,
                        resident.corporation_id AS resident_corporation_id,
                        killmail.killmail_id,killmail.occurred_at,killmail.occurred_at::date AS day
                 FROM killmails AS killmail
                 JOIN killmail_participants AS victim USING(killmail_id,occurred_at)
                 JOIN killmail_participants AS attacker USING(killmail_id,occurred_at)
                 JOIN materialize_residents AS resident
                   ON resident.solar_system_id=killmail.solar_system_id
                  AND resident.corporation_id=COALESCE(victim.event_corporation_id,victim.corporation_id)
                 JOIN materialize_potentials AS potential
                   ON potential.solar_system_id=killmail.solar_system_id
                  AND potential.corporation_id=COALESCE(attacker.event_corporation_id,attacker.corporation_id)
                 WHERE victim.role='victim' AND attacker.role IN ('attacker','final_blow')
                   AND killmail.occurred_at >= %s AND killmail.occurred_at < %s
                 UNION
                 SELECT DISTINCT killmail.solar_system_id,
                        potential.corporation_id,resident.corporation_id,
                        killmail.killmail_id,killmail.occurred_at,killmail.occurred_at::date AS day
                 FROM killmails AS killmail
                 JOIN killmail_participants AS victim USING(killmail_id,occurred_at)
                 JOIN killmail_participants AS attacker USING(killmail_id,occurred_at)
                 JOIN materialize_residents AS resident
                   ON resident.solar_system_id=killmail.solar_system_id
                  AND resident.corporation_id=COALESCE(attacker.event_corporation_id,attacker.corporation_id)
                 JOIN materialize_potentials AS potential
                   ON potential.solar_system_id=killmail.solar_system_id
                  AND potential.corporation_id=COALESCE(victim.event_corporation_id,victim.corporation_id)
                 WHERE victim.role='victim' AND attacker.role IN ('attacker','final_blow')
                   AND killmail.occurred_at >= %s AND killmail.occurred_at < %s
                   AND NOT EXISTS (
                     SELECT 1 FROM structure_loss_events AS own_structure
                     WHERE own_structure.killmail_id=killmail.killmail_id
                       AND own_structure.solar_system_id=killmail.solar_system_id
                       AND own_structure.owner_corporation_id=potential.corporation_id
                   )
               ), weekly_events AS (
                 SELECT anchor.solar_system_id,anchor.candidate_corporation_id,
                        anchor.killmail_id,anchor.occurred_at,
                        count(DISTINCT (windowed.killmail_id,windowed.occurred_at)) AS events_in_week
                 FROM opposing_events AS anchor
                 JOIN opposing_events AS windowed
                   ON windowed.solar_system_id=anchor.solar_system_id
                  AND windowed.candidate_corporation_id=anchor.candidate_corporation_id
                  AND windowed.occurred_at >= anchor.occurred_at
                  AND windowed.occurred_at < anchor.occurred_at + (%s * interval '1 day')
                 GROUP BY anchor.solar_system_id,anchor.candidate_corporation_id,
                          anchor.killmail_id,anchor.occurred_at
               )
               SELECT events.solar_system_id,events.candidate_corporation_id,
                      count(DISTINCT (events.killmail_id,events.occurred_at)),count(DISTINCT events.day),
                      array_agg(DISTINCT events.resident_corporation_id ORDER BY events.resident_corporation_id),
                      max(weekly.events_in_week)
               FROM opposing_events AS events
               JOIN weekly_events AS weekly
                 ON weekly.solar_system_id=events.solar_system_id
                AND weekly.candidate_corporation_id=events.candidate_corporation_id
                AND weekly.killmail_id=events.killmail_id AND weekly.occurred_at=events.occurred_at
               GROUP BY events.solar_system_id,events.candidate_corporation_id""",
        (
            first_day, as_of.fromordinal(as_of.toordinal() + 1),
            first_day, as_of.fromordinal(as_of.toordinal() + 1),
            conflict_window_days,
        ),
    )
    conflicts = {
        (row[1], row[0]): ConflictEvidence(row[2], row[3], tuple(row[4]), row[5])
        for row in cursor.fetchall()
    }
    cursor.execute("DROP TABLE materialize_residents,materialize_potentials")
    return conflicts
