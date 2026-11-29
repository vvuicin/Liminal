"""Explain corporation residency candidates for one or more J-space systems."""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta

import psycopg2
from psycopg2.extensions import connection as Connection

from app.residency.scoring import (
    DEFAULT_RESIDENCY_CONFIG,
    CorporationDailyActivity,
    ResidencyScore,
    ResidencyScoringConfig,
    SystemEligibility,
    score_corporation_system,
)


@dataclass(frozen=True)
class SystemVerification:
    j_name: str
    eligibility: SystemEligibility
    as_of: date
    covered_days: int
    config: ResidencyScoringConfig
    scores: tuple[ResidencyScore, ...]


def load_system_verification(
    connection: Connection,
    *,
    system_name: str,
    as_of: date,
    corporation_id: int | None = None,
    config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
) -> SystemVerification:
    """Load public daily aggregate facts and produce no database side effects."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT j_name,solar_system_id,residency_inference_allowed,
                      can_anchor_structures,has_npc_stations
               FROM wormhole_systems
               WHERE lower(j_name)=lower(%s)""",
            (system_name,),
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError(f"unknown J-space system: {system_name}")
        j_name, system_id, inference_allowed, can_anchor, has_stations = row
        eligibility = SystemEligibility(
            solar_system_id=system_id,
            residency_inference_allowed=inference_allowed,
            can_anchor_structures=can_anchor,
            has_npc_stations=has_stations,
        )
        first_day = as_of - timedelta(days=config.window_days - 1)
        cursor.execute(
            """SELECT count(DISTINCT day)
               FROM data_coverage_daily
               WHERE solar_system_id=%s AND day BETWEEN %s AND %s
                 AND (everef_imported OR zkill_reconciled OR r2z2_count > 0)""",
            (system_id, first_day, as_of),
        )
        covered_days = cursor.fetchone()[0]
        cursor.execute(
            """WITH candidates AS (
                 SELECT DISTINCT corporation_id
                 FROM corp_system_daily
                 WHERE solar_system_id=%s AND day BETWEEN %s AND %s
                   AND (%s::bigint IS NULL OR corporation_id=%s)
               )
               SELECT activity.corporation_id,activity.solar_system_id,activity.day,
                      activity.kills,activity.losses,activity.utility_losses,
                      activity.pod_losses,activity.ratting_losses,
                      activity.structure_losses,activity.encounters,
                      activity.active_pilot_ids
               FROM corp_system_daily AS activity
               JOIN candidates USING(corporation_id)
               WHERE activity.day BETWEEN %s AND %s
               ORDER BY activity.corporation_id,activity.day,activity.solar_system_id""",
            (
                system_id,
                first_day,
                as_of,
                corporation_id,
                corporation_id,
                first_day,
                as_of,
            ),
        )
        activities_by_corporation: dict[int, list[CorporationDailyActivity]] = {}
        for activity_row in cursor:
            corporation_id = activity_row[0]
            activities_by_corporation.setdefault(corporation_id, []).append(
                CorporationDailyActivity(
                    corporation_id=corporation_id,
                    solar_system_id=activity_row[1],
                    day=activity_row[2],
                    kills=activity_row[3],
                    losses=activity_row[4],
                    utility_losses=activity_row[5],
                    pod_losses=activity_row[6],
                    ratting_losses=activity_row[7],
                    structure_losses=activity_row[8],
                    encounters=activity_row[9],
                    active_pilot_ids=tuple(activity_row[10]),
                )
            )
    scores = tuple(
        sorted(
            (
                score_corporation_system(
                    corporation_id=corporation_id,
                    solar_system_id=system_id,
                    activities=activities,
                    eligibility=eligibility,
                    covered_days=covered_days,
                    as_of=as_of,
                    config=config,
                )
                for corporation_id, activities in activities_by_corporation.items()
            ),
            key=lambda score: (-score.score, score.corporation_id),
        )
    )
    return SystemVerification(j_name, eligibility, as_of, covered_days, config, scores)


def format_verification(report: SystemVerification, *, limit: int) -> str:
    """Render a stable, evidence-first CLI report without sensitive data."""
    lines = [
        f"System: {report.j_name} ({report.eligibility.solar_system_id})",
        f"As of: {report.as_of.isoformat()}",
        (
            "Eligibility: "
            f"residency_inference_allowed={report.eligibility.residency_inference_allowed}; "
            f"can_anchor_structures={report.eligibility.can_anchor_structures}; "
            f"has_npc_stations={report.eligibility.has_npc_stations}"
        ),
        f"Source coverage: {report.covered_days}/{report.config.window_days} system-days",
        f"Scoring configuration: {report.config.version}",
        (
            "Score formula: min(50, active days × 10) + min(30, unique pilots × 3) "
            "+ min(20, local losses × 4), capped at 100."
        ),
        (
            "Potential-resident conflict filter: suppress when repeated combat with "
            "established residents reaches "
            f"{report.config.conflict_filter_minimum_events} events within any "
            f"{report.config.conflict_filter_window_days}-day window."
        ),
    ]
    if not report.scores:
        lines.append("No observed player-corporation activity in this window; no residency conclusion.")
        return "\n".join(lines)
    lines.append("Candidates:")
    for index, score in enumerate(report.scores[:limit], start=1):
        observed = score.evidence["observed_activity"]
        limitations = score.evidence["observation_limitations"]
        lines.extend(
            (
                (
                    f"  {index}. corporation_id={score.corporation_id} "
                    f"disposition={score.disposition} score={score.score:.2f} "
                    f"confidence={score.confidence:.2f}"
                ),
                (
                    "     observed: "
                    f"days={observed['active_days']} weeks={observed['active_weeks']} "
                    f"local_losses={observed['local_losses']} "
                    f"pilots={observed['unique_pilots']}"
                ),
                (
                    "     features: "
                    f"activity_presence={score.feature_breakdown['activity_presence_score']} "
                    f"unique_pilots={score.feature_breakdown['unique_pilot_score']} "
                    f"local_losses={score.feature_breakdown['local_loss_score']} "
                    f"coverage_below_recommended={limitations['coverage_below_recommended']}"
                ),
            )
        )
    lines.append("Limitation: observed public combat is not proof of presence or absence.")
    return "\n".join(lines)


def _default_as_of(connection: Connection) -> date:
    with connection.cursor() as cursor:
        cursor.execute("SELECT max(day) FROM corp_system_daily")
        row = cursor.fetchone()
    if row is None or row[0] is None:
        raise ValueError("no corporation daily aggregates are available")
    return row[0]


def _config_for_window(window_days: int | None) -> ResidencyScoringConfig:
    if window_days is None:
        return DEFAULT_RESIDENCY_CONFIG
    return replace(
        DEFAULT_RESIDENCY_CONFIG,
        version=f"{DEFAULT_RESIDENCY_CONFIG.version}-window-{window_days}",
        window_days=window_days,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--system", action="append", required=True, help="J-name or Thera")
    parser.add_argument("--as-of", type=date.fromisoformat)
    parser.add_argument("--corporation-id", type=int)
    parser.add_argument("--window-days", type=int)
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    if args.limit <= 0:
        parser.error("--limit must be positive")
    config = _config_for_window(args.window_days)
    with psycopg2.connect(os.environ["DATABASE_URL"]) as connection:
        as_of = args.as_of or _default_as_of(connection)
        from app.history.ruleset_pointer import resolve_ruleset_id
        from app.residency.episode_store import has_episode_projection, load_assessments
        if args.window_days is None and has_episode_projection(connection, resolve_ruleset_id(connection, None)):
            for system in args.system:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT solar_system_id FROM wormhole_systems WHERE lower(j_name)=lower(%s)", (system,))
                    row = cursor.fetchone()
                    if row is None:
                        parser.error(f"unknown system {system}")
                results = load_assessments(connection, as_of=as_of, system_id=row[0]).get(row[0], {})
                selected = [r for r in results.values() if args.corporation_id is None or r.corporation_id == args.corporation_id]
                print(json.dumps({"system": system, "as_of": str(as_of),
                    "corporations": [{k:v for k,v in asdict(r).items()
                        if k not in {"accepted_support","potential_support","boundary_provenance"}}
                        for r in selected[:args.limit]]}, default=str))
            return
        for index, system_name in enumerate(args.system):
            if index:
                print()
            print(
                format_verification(
                    load_system_verification(
                        connection,
                        system_name=system_name,
                        as_of=as_of,
                        corporation_id=args.corporation_id,
                        config=config,
                    ),
                    limit=args.limit,
                )
            )


if __name__ == "__main__":
    main()
