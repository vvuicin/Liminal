"""Read-only public System Intelligence reports from materialized score data."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Annotated, Any

import psycopg2
from fastapi import APIRouter, HTTPException, Path, Query, Response

from app.activity.time_windows import infer_activity_window
from app.core.config import settings
from app.history.window import public_history_cutoff
from app.reference_data.report import load_system_reference, load_wormhole_type
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG, ResidencyDisposition

router = APIRouter()
J_SYSTEM_PATTERN = r"^(?:[Jj]\d{6}|[Jj]1226-0|[Tt]hera|[A-Za-z]+ [A-Za-z]+)$"
MAX_CANDIDATES_PER_GROUP = 24
SUGGESTION_LIMIT = 20


def connect_database() -> psycopg2.extensions.connection:
    """Open a short-lived public-reporting connection."""
    return psycopg2.connect(settings.database_url, connect_timeout=2)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _serialize_celestial_layout(
    rows: list[tuple[Any, ...]],
) -> list[dict[str, Any]]:
    """Return positioned permanent bodies suitable for the public system map."""
    layout = []
    for row in rows:
        if row[1] not in {"star", "planet", "moon"}:
            continue
        coordinates = row[6:9]
        if row[1] == "star" and all(value is None for value in coordinates):
            coordinates = (0.0, 0.0, 0.0)
        if any(value is None or not isfinite(float(value)) for value in coordinates):
            continue
        layout.append(
            {
                "celestial_id": row[0],
                "kind": row[1],
                "type_name": row[2],
                "orbit_id": row[3],
                "celestial_index": row[4],
                "orbit_index": row[5],
                "position_x": float(coordinates[0]),
                "position_y": float(coordinates[1]),
                "position_z": float(coordinates[2]),
            }
        )
    return layout


@router.get("/systems/suggest")
def suggest_systems(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Offer local J-code and Anoik-name prefixes for the search field."""
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Enter at least two characters")
    literal = query.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    prefix = f"{literal}%"
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT system.solar_system_id,system.j_name,reference.anoik_name
               FROM wormhole_systems AS system
               LEFT JOIN wormhole_system_reference AS reference USING(solar_system_id)
               WHERE lower(system.j_name) LIKE %s OR lower(reference.anoik_name) LIKE %s
               ORDER BY CASE WHEN lower(system.j_name)=lower(%s) THEN 0
                             WHEN lower(system.j_name) LIKE %s THEN 1 ELSE 2 END,
                        lower(system.j_name),system.solar_system_id
               LIMIT %s""",
            (prefix, prefix, query, prefix, SUGGESTION_LIMIT + 1),
        )
        rows = cursor.fetchall()
    return {
        "matches": [{"solar_system_id": row[0], "j_name": row[1],
                     "anoik_name": row[2], "system_url": f"/?system={row[1]}"}
                    for row in rows[:SUGGESTION_LIMIT]],
        "has_more": len(rows) > SUGGESTION_LIMIT,
    }


@router.get("/systems/{j_name}")
def system_report(
    j_name: Annotated[str, Path(pattern=J_SYSTEM_PATTERN)],
) -> dict[str, Any]:
    """Return public, precomputed intelligence for one J-system or Thera."""
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute(
            """SELECT solar_system_id,j_name,region_id,wormhole_class,effect,statics,
                      is_shattered,can_anchor_structures,has_npc_stations,
                      residency_inference_allowed
               FROM wormhole_systems AS system
               LEFT JOIN wormhole_system_reference AS reference USING(solar_system_id)
               WHERE lower(system.j_name)=lower(%s) OR lower(reference.anoik_name)=lower(%s)
               ORDER BY (lower(system.j_name)=lower(%s)) DESC LIMIT 1""",
            (j_name, j_name, j_name),
        )
        system = cursor.fetchone()
        if system is None:
            raise HTTPException(status_code=404, detail="J-space system not found")
        system_id = system[0]
        history_cutoff = public_history_cutoff(connection)
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        ruleset_id = cursor.fetchone()[0]
        cursor.execute(
            """SELECT statics.wormhole_code,types.destination_class
               FROM wormhole_system_statics AS statics
               JOIN wormhole_types AS types USING(wormhole_code)
               WHERE statics.solar_system_id=%s ORDER BY statics.ordinal""",
            (system_id,),
        )
        statics = [
            {"wormhole_code": code, "destination_class": destination_class}
            for code, destination_class in cursor.fetchall()
        ]
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM reference_imports WHERE source_name='anoik')"
        )
        static_data_status = "available" if cursor.fetchone()[0] else "unavailable"
        reference = load_system_reference(cursor, system_id)
        cursor.execute(
            """SELECT celestial_id,kind,type_name,orbit_id,celestial_index,orbit_index,
                      position_x,position_y,position_z
               FROM wormhole_celestials
               WHERE solar_system_id=%s AND kind IN ('star','planet','moon')
               ORDER BY CASE kind WHEN 'star' THEN 0 WHEN 'planet' THEN 1 ELSE 2 END,
                        celestial_index NULLS FIRST,orbit_id NULLS FIRST,
                        orbit_index NULLS FIRST,celestial_id""",
            (system_id,),
        )
        celestial_layout = _serialize_celestial_layout(cursor.fetchall())
        cursor.execute(
            """SELECT count(DISTINCT day),min(day),max(day),
                      count(*) FILTER (WHERE everef_imported),sum(r2z2_count),
                      count(*) FILTER (WHERE zkill_reconciled),
                      count(*) FILTER (WHERE everef_imported OR zkill_reconciled)
               FROM data_coverage_daily
               WHERE solar_system_id=%s""",
            (system_id,),
        )
        coverage_days, coverage_start, coverage_end, everef_days, r2z2_events, zkill_days, reconciled_days = (
            cursor.fetchone()
        )
        structure_losses, eviction_events = _load_eviction_intelligence(
            cursor, system_id=system_id, ruleset_id=ruleset_id,
            cutoff=history_cutoff,
        )
        score_rows_by_disposition: dict[str, list[tuple[Any, ...]]] = {}
        for disposition in (
            ResidencyDisposition.RESIDENT_CANDIDATE,
            ResidencyDisposition.POTENTIAL_RESIDENT,
        ):
            cursor.execute(
                """SELECT score.corporation_id,corporation.name,score.score,score.confidence,
                          score.feature_breakdown,
                          score.computed_at,corporation.alliance_id,alliance.name,score.config_version
                   FROM corp_residency_scores AS score
                   LEFT JOIN corporations AS corporation USING(corporation_id)
                   LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
                   WHERE score.solar_system_id=%s
                     AND (score.config_version=%s OR score.feature_breakdown->'evidence'->>'algorithm' IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14','corp-residency-v15','corp-residency-v16','corp-residency-v17'))
                     AND score.ruleset_id=%s
                     AND score.corporation_id >= 2000000
                     AND score.feature_breakdown->>'disposition'=%s
                     AND (COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'active_days')::integer, 0) >= 3
                       OR score.feature_breakdown->'evidence'->>'algorithm' IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14','corp-residency-v15','corp-residency-v16','corp-residency-v17'))
                   ORDER BY score.score DESC,
                            COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'active_days')::integer, 0) DESC,
                            COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'active_weeks')::integer, 0) DESC,
                            COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'local_losses')::integer, 0) DESC,
                            score.corporation_id
                   LIMIT %s""",
                (
                    system_id,
                    DEFAULT_RESIDENCY_CONFIG.version,
                    ruleset_id,
                    disposition,
                    MAX_CANDIDATES_PER_GROUP,
                ),
            )
            score_rows_by_disposition[disposition] = cursor.fetchall()
        score_as_of = next(
            (
                date.fromisoformat(row[4]["as_of"])
                for rows in score_rows_by_disposition.values()
                for row in rows
                if row[4].get("as_of")
            ),
            None,
        )
        recent_interactions_as_of = _utc_now()
        recent_interactions = _load_recent_interactions(
            cursor, system_id=system_id, observed_at=recent_interactions_as_of,
        )
        candidate_activity_metadata = _load_candidate_activity_metadata(
            cursor,
            system_id=system_id,
            as_of=score_as_of,
            corporation_ids=[
                row[0]
                for disposition_rows in score_rows_by_disposition.values()
                for row in disposition_rows
            ],
        )
        cursor.execute(
            """SELECT history.entity_id,
                      GREATEST(history.valid_from,%s::date::timestamptz),history.valid_to,
                      history.last_observed_at,history.status,history.confidence,
                      history.summary_evidence,history.config_version,corporation.name,
                      (history.valid_from <= %s::date OR EXISTS(
                        SELECT 1 FROM corp_system_daily AS daily
                         WHERE daily.solar_system_id=history.solar_system_id
                           AND daily.corporation_id=history.entity_id
                           AND daily.day=%s::date
                           AND cardinality(daily.active_pilot_ids) > 0
                           AND daily.kills + daily.losses > 0
                      ))
               FROM residency_history AS history
               LEFT JOIN corporations AS corporation
                 ON corporation.corporation_id=history.entity_id
               WHERE history.solar_system_id=%s AND history.entity_type='corporation'
                 AND history.ruleset_id=%s
                 AND entity_id >= 2000000
                 AND (history.valid_to IS NULL OR history.valid_to >= %s::date)
               ORDER BY history.valid_from DESC""",
            (history_cutoff, history_cutoff, history_cutoff, system_id, ruleset_id, history_cutoff),
        )
        historical_residents = [
            {
                "corporation_id": row[0],
                "corporation_name": row[8],
                "valid_from": row[1],
                "valid_to": row[2],
                "last_active_at": row[3],
                "status": row[4],
                "confidence": row[5],
                "evidence": {**(row[6] or {}), **({"window_limited": True} if row[9] else {})},
                "config_version": row[7],
            }
            for row in cursor.fetchall()
        ]
        # Use all current assessments, not the limited cards shown above. A
        # returned resident beyond the card limit must not become "past".
        cursor.execute(
            """SELECT corporation_id FROM corp_residency_scores
               WHERE solar_system_id=%s AND ruleset_id=%s
                 AND feature_breakdown->>'disposition'
                   IN ('resident_candidate','potential_resident')""",
            (system_id, ruleset_id),
        )
        current_corporation_ids = {row[0] for row in cursor.fetchall()}
        latest_episodes = {}
        for episode in historical_residents:  # newest first
            latest_episodes.setdefault(episode["corporation_id"], episode)
        past_residents = [episode for cid, episode in latest_episodes.items()
                          if cid not in current_corporation_ids
                          and episode["status"] in {"likely_moved_out", "likely_evicted"}]
        possible_past_residents = (
            _load_possible_past_residents(
                cursor, system_id=system_id, ruleset_id=ruleset_id,
                cutoff=history_cutoff,
            )
            if system[9] else []
        )
        cursor.execute(
            """SELECT max(day) FROM archive_import_runs
               WHERE status='completed'"""
        )
        archive_end = cursor.fetchone()[0]
        # Archive completeness bounds retained history, not timely positive facts.
        # The newest cell always ends on the report's UTC date.
        timeline_end = recent_interactions_as_of.date()
        if archive_end is not None:
            timeline_start = history_cutoff
        else:
            cursor.execute(
                """SELECT min(day) FROM (
                     SELECT day FROM corp_system_daily WHERE solar_system_id=%s
                     UNION ALL
                     SELECT (occurred_at AT TIME ZONE 'UTC')::date
                     FROM killmails WHERE solar_system_id=%s AND occurred_at<=%s
                     UNION ALL
                     SELECT (occurred_at AT TIME ZONE 'UTC')::date
                     FROM structure_loss_events WHERE solar_system_id=%s AND occurred_at<=%s
                   ) AS available_facts""",
                (system_id, system_id, recent_interactions_as_of,
                 system_id, recent_interactions_as_of),
            )
            available_start = cursor.fetchone()[0]
            timeline_start = min(
                day for day in (coverage_start, available_start, timeline_end)
                if day is not None
            )
        timeline_names: dict[int, str | None] = {}
        timeline_ranks: dict[int, int] = {}
        for rank, disposition in enumerate((
            ResidencyDisposition.RESIDENT_CANDIDATE,
            ResidencyDisposition.POTENTIAL_RESIDENT,
        )):
            for row in score_rows_by_disposition[disposition]:
                timeline_names[row[0]] = row[1]
                timeline_ranks[row[0]] = min(timeline_ranks.get(row[0], rank), rank)
        for resident in historical_residents:
            corporation_id = resident["corporation_id"]
            timeline_names.setdefault(corporation_id, resident["corporation_name"])
            rank = 2 if resident["status"] == "likely_evicted" else 3
            timeline_ranks[corporation_id] = min(timeline_ranks.get(corporation_id, rank), rank)
        for resident in possible_past_residents:
            corporation_id = resident["corporation_id"]
            timeline_names.setdefault(corporation_id, resident["corporation_name"])
            timeline_ranks[corporation_id] = min(timeline_ranks.get(corporation_id, 4), 4)
        structure_loss_days_by_corporation: dict[int, list[date]] = {}
        for loss in structure_losses:
            if loss["occurred_at"] > recent_interactions_as_of:
                continue
            corporation_id = (
                loss["affected_corporation_id"]
                or loss["owner_corporation_id"]
            )
            if corporation_id is None:
                continue
            corporation_name = (
                loss["affected_corporation_name"]
                if loss["affected_corporation_id"]
                else loss["owner_corporation_name"]
            )
            timeline_names.setdefault(corporation_id, corporation_name)
            timeline_ranks[corporation_id] = min(timeline_ranks.get(corporation_id, 4), 4)
            structure_loss_days_by_corporation.setdefault(corporation_id, []).append(
                loss["occurred_at"].date()
            )
        for event in eviction_events:
            if event["last_loss_at"] > recent_interactions_as_of:
                continue
            corporation_id = event["affected_corporation_id"]
            if corporation_id is None:
                continue
            timeline_names.setdefault(corporation_id, event["affected_corporation_name"])
            if event["status"] != "likely_evicted":
                timeline_ranks[corporation_id] = min(timeline_ranks.get(corporation_id, 4), 4)
                continue
            timeline_ranks[corporation_id] = min(timeline_ranks.get(corporation_id, 2), 2)
            structure_loss_days_by_corporation.setdefault(corporation_id, []).append(
                event["last_loss_at"].date()
            )
        timeline_corporation_ids = sorted(
            timeline_names,
            key=lambda corporation_id: (
                timeline_ranks.get(corporation_id, 4),
                (timeline_names[corporation_id] or "").lower(),
                corporation_id,
            ),
        )
        activity_days_by_corporation = _load_activity_timeline(
            cursor, system_id=system_id, corporation_ids=timeline_corporation_ids,
            start_day=timeline_start, observed_at=recent_interactions_as_of,
        )
        timeline_corporation_ids.sort(
            key=lambda corporation_id: (
                -len(activity_days_by_corporation.get(corporation_id, [])),
                -(max(activity_days_by_corporation.get(corporation_id, []), default=date.min).toordinal()),
                (timeline_names[corporation_id] or "").lower(),
                corporation_id,
            )
        )
        activity_timeline = {
            "start_day": timeline_start,
            "end_day": timeline_end,
            "corporations": [
                {
                    "corporation_id": corporation_id,
                    "corporation_name": timeline_names[corporation_id],
                    "active_days": activity_days_by_corporation.get(corporation_id, []),
                    "structure_loss_days": sorted(
                        day for day in structure_loss_days_by_corporation.get(corporation_id, [])
                        if timeline_start <= day <= timeline_end
                    ),
                }
                for corporation_id in timeline_corporation_ids
            ],
        }

    candidates_by_disposition = {
        disposition: [_serialize_score_row(row) for row in rows]
        for disposition, rows in score_rows_by_disposition.items()
    }
    resident_eligible = system[9]
    current_likely_residents = (
        [{
            **candidate,
            "activity_window": candidate_activity_metadata.get(
                candidate["corporation_id"], {}
            ).get("activity_window"),
            "last_active_at": candidate_activity_metadata.get(
                candidate["corporation_id"], {}
            ).get("last_active_at"),
        } for candidate in candidates_by_disposition[
            ResidencyDisposition.RESIDENT_CANDIDATE
        ]]
        if resident_eligible
        else []
    )
    potential_residents = (
        [{
            **candidate,
            "activity_window": candidate_activity_metadata.get(
                candidate["corporation_id"], {}
            ).get("activity_window"),
            "last_active_at": candidate_activity_metadata.get(
                candidate["corporation_id"], {}
            ).get("last_active_at"),
        } for candidate in candidates_by_disposition[
            ResidencyDisposition.POTENTIAL_RESIDENT
        ]]
        if resident_eligible
        else []
    )
    latest_computed_at = max(
        (
            candidate["computed_at"]
            for candidates in candidates_by_disposition.values()
            for candidate in candidates
            if candidate["computed_at"]
        ),
        default=None,
    )
    limitations = [
        "Public killmail observations are incomplete and never prove presence or absence."
    ]
    if not resident_eligible:
        limitations.append(
            "This shattered/C13 system is residency-ineligible; permanent residents are not inferred."
        )
    if not current_likely_residents and not potential_residents and not recent_interactions:
        limitations.append("No groups met the minimum three-day activity threshold.")
    return {
        "system": {
            "solar_system_id": system_id,
            "j_name": system[1],
            "region_id": system[2],
            "wormhole_class": system[3],
            "effect": system[4],
            "statics": statics,
            "static_data_status": static_data_status,
            "is_shattered": system[6],
            "can_anchor_structures": system[7],
            "has_npc_stations": system[8],
            "residency_inference_allowed": resident_eligible,
            "celestial_layout": celestial_layout,
        },
        "reference": reference,
        "current_likely_residents": current_likely_residents,
        "potential_residents": potential_residents,
        "recent_interactions": recent_interactions,
        "recent_interactions_as_of": recent_interactions_as_of.isoformat().replace("+00:00", "Z"),
        "historical_residents": historical_residents,
        "past_residents": past_residents,
        "possible_past_residents": possible_past_residents,
        "activity_timeline": activity_timeline,
        "observed_facts": {
            "public_structure_loss_count": len(structure_losses),
            "structure_losses": structure_losses,
        },
        "eviction_events": eviction_events,
        "coverage": {
            "covered_system_days": coverage_days,
            "first_day": coverage_start,
            "last_day": coverage_end,
            "everef_system_days": everef_days,
            "zkill_reconciled_system_days": zkill_days,
            "reconciled_system_days": reconciled_days,
            "r2z2_events": r2z2_events or 0,
        },
        "as_of": latest_computed_at,
        "score_version": next((row[8] for rows in score_rows_by_disposition.values()
                               for row in rows if len(row) > 8),
                              next((r["config_version"] for r in historical_residents), DEFAULT_RESIDENCY_CONFIG.version)),
        "empty_state_message": (
            "No groups met the minimum three-day activity threshold."
            if not current_likely_residents and not potential_residents and not recent_interactions
            else None
        ),
        "limitations": limitations,
    }


@router.get("/wormholes/{code}")
def wormhole_type_detail(code: Annotated[str, Path(pattern=r"^[A-Za-z][0-9]{3}$")]) -> dict[str, Any]:
    """Look up one locally stored wormhole connection type."""
    with connect_database() as connection, connection.cursor() as cursor:
        detail = load_wormhole_type(cursor, code)
    if detail is None:
        raise HTTPException(status_code=404, detail="Wormhole type not found")
    return detail


@router.get("/systems/{j_name}/recent-interactions")
def recent_interactions_feed(
    j_name: Annotated[str, Path(pattern=J_SYSTEM_PATTERN)], response: Response,
) -> dict[str, Any]:
    """Return only the rolling public kill feed for an open system page."""
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT solar_system_id FROM wormhole_systems WHERE lower(j_name)=lower(%s)",
            (j_name,),
        )
        system = cursor.fetchone()
        if system is None:
            raise HTTPException(status_code=404, detail="J-space system not found")
        observed_at = _utc_now()
        interactions = _load_recent_interactions(
            cursor, system_id=system[0], observed_at=observed_at,
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        "recent_interactions": interactions,
        "recent_interactions_as_of": observed_at.isoformat().replace("+00:00", "Z"),
    }


def _load_eviction_intelligence(
    cursor: Any, *, system_id: int, ruleset_id: str, cutoff: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return observed losses separately from inferred event assessments."""
    cursor.execute(
        """SELECT loss.killmail_id,loss.occurred_at,loss.owner_corporation_id,
                  owner.name,loss.structure_type_id,type_classification.type_name,
                  loss.structure_tier,loss.co_defender_corp_ids,
                  correlation.affected_corporation_id,affected.name,
                  correlation.correlation_kind,correlation.eligible_for_assessment,
                  correlation.rationale,
                  victim_character.name,victim_corporation.name,victim_ship.type_name,
                  victim.ship_type_id,final_blow_character.name,
                  final_blow_corporation.name,final_blow_ship.type_name,
                  COALESCE(killmail.total_value_isk,
                    NULLIF(killmail.raw_json->'zkb'->>'totalValue', '')::numeric,
                    NULLIF(killmail.raw_json->>'totalValue', '')::numeric)
             FROM structure_loss_events AS loss
             LEFT JOIN killmails AS killmail
               ON (killmail.killmail_id,killmail.occurred_at)=(loss.killmail_id,loss.occurred_at)
             LEFT JOIN corporations AS owner ON owner.corporation_id=loss.owner_corporation_id
             LEFT JOIN eve_type_classifications AS type_classification
               ON type_classification.type_id=loss.structure_type_id
             LEFT JOIN structure_loss_correlations AS correlation
               ON correlation.killmail_id=loss.killmail_id AND correlation.ruleset_id=%s
             LEFT JOIN corporations AS affected
               ON affected.corporation_id=correlation.affected_corporation_id
             LEFT JOIN killmail_participants AS victim
               ON (victim.killmail_id,victim.occurred_at)=(loss.killmail_id,loss.occurred_at)
              AND victim.role='victim'
             LEFT JOIN characters AS victim_character
               ON victim_character.character_id=victim.character_id
             LEFT JOIN corporations AS victim_corporation
               ON victim_corporation.corporation_id=COALESCE(victim.event_corporation_id,victim.corporation_id)
             LEFT JOIN eve_type_classifications AS victim_ship
               ON victim_ship.type_id=victim.ship_type_id
             LEFT JOIN LATERAL (
               SELECT participant.* FROM killmail_participants AS participant
               WHERE (participant.killmail_id,participant.occurred_at)=(loss.killmail_id,loss.occurred_at)
                 AND participant.role='final_blow'
               LIMIT 1
             ) AS final_blow ON TRUE
             LEFT JOIN characters AS final_blow_character
               ON final_blow_character.character_id=final_blow.character_id
             LEFT JOIN corporations AS final_blow_corporation
               ON final_blow_corporation.corporation_id=COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
             LEFT JOIN eve_type_classifications AS final_blow_ship
               ON final_blow_ship.type_id=final_blow.ship_type_id
             WHERE loss.solar_system_id=%s
               AND loss.occurred_at >= %s::date
               AND loss.structure_tier IN ('high_residency','medium_utility')
             ORDER BY loss.occurred_at DESC,loss.killmail_id DESC""",
        (ruleset_id, system_id, cutoff),
    )
    losses = [
        {
            "killmail_id": row[0], "occurred_at": row[1],
            "owner_corporation_id": row[2], "owner_corporation_name": row[3],
            "structure_type_id": row[4], "structure_name": row[5],
            "structure_tier": row[6], "co_defender_corp_ids": row[7],
            "affected_corporation_id": row[8], "affected_corporation_name": row[9],
            "correlation_kind": row[10], "eligible_for_assessment": row[11],
            "correlation_rationale": row[12],
            "victim_name": row[13], "victim_corporation_name": row[14],
            "ship_name": row[15], "ship_type_id": row[16],
            "final_blow_name": row[17], "final_blow_corporation_name": row[18],
            "final_blow_ship_name": row[19], "total_value": row[20],
        }
        for row in cursor.fetchall()
    ]
    cursor.execute(
        """SELECT event.event_id,event.affected_corporation_id,corporation.name,
                  event.first_loss_at,event.last_loss_at,event.status,event.confidence,
                  event.rationale,event.pre_loss_metrics,event.post_loss_metrics,
                  event.last_assessed_at,
                  count(link.killmail_id) FILTER (WHERE linked_loss.structure_tier
                    IN ('high_residency','medium_utility'))
             FROM eviction_events AS event
             LEFT JOIN corporations AS corporation
               ON corporation.corporation_id=event.affected_corporation_id
             LEFT JOIN eviction_event_structure_losses AS link
               ON link.event_id=event.event_id AND link.ruleset_id=%s
             LEFT JOIN structure_loss_events AS linked_loss
               ON linked_loss.killmail_id=link.killmail_id
             WHERE event.solar_system_id=%s AND event.ruleset_id=%s
               AND event.last_loss_at >= %s::date
             GROUP BY event.event_id,corporation.name
             HAVING count(link.killmail_id) FILTER (WHERE linked_loss.structure_tier
               IN ('high_residency','medium_utility')) > 0
             ORDER BY event.last_loss_at DESC,event.event_id DESC""",
        (ruleset_id, system_id, ruleset_id, cutoff),
    )
    events = [
        {
            "event_id": str(row[0]), "affected_corporation_id": row[1],
            "affected_corporation_name": row[2], "first_loss_at": row[3],
            "last_loss_at": row[4], "status": row[5], "confidence": row[6],
            "rationale": row[7], "pre_loss_metrics": row[8],
            "post_loss_metrics": row[9], "last_assessed_at": row[10],
            "structure_loss_count": row[11],
        }
        for row in cursor.fetchall()
    ]
    return losses, events


def _load_possible_past_residents(
    cursor: Any, *, system_id: int, ruleset_id: str, cutoff: date
) -> list[dict[str, Any]]:
    """Surface home-capable losses without claiming confirmed residency or eviction."""
    cursor.execute(
        """SELECT loss.owner_corporation_id,corporation.name,
                  count(*) AS loss_count,min(loss.occurred_at),max(loss.occurred_at),
                  count(*) FILTER (WHERE loss.structure_tier='high_residency'),
                  count(*) FILTER (WHERE loss.structure_tier='medium_utility')
           FROM structure_loss_events AS loss
           LEFT JOIN corporations AS corporation
             ON corporation.corporation_id=loss.owner_corporation_id
           LEFT JOIN structure_loss_correlations AS correlation
             ON correlation.killmail_id=loss.killmail_id AND correlation.ruleset_id=%s
           WHERE loss.solar_system_id=%s
             AND loss.occurred_at >= %s::date
             AND loss.owner_corporation_id >= 2000000
             AND loss.structure_tier IN ('high_residency','medium_utility')
             AND COALESCE(correlation.rationale->>'reason','') NOT IN
               ('attacker_staging','destroyed_by_established_residents',
                'destroyed_by_resident_alliance','unconfirmed_owner_opposed_local_alliance')
             AND NOT EXISTS (
               SELECT 1 FROM residency_history AS history
               WHERE history.solar_system_id=loss.solar_system_id
                 AND history.entity_type='corporation'
                 AND history.ruleset_id=%s
                 AND history.entity_id=loss.owner_corporation_id
                 AND (history.valid_to IS NULL OR history.valid_to >= %s::date))
             AND NOT EXISTS (
               SELECT 1 FROM corp_residency_scores AS score
               WHERE score.solar_system_id=loss.solar_system_id
                 AND score.corporation_id=loss.owner_corporation_id
                 AND (score.config_version=%s OR score.feature_breakdown->'evidence'->>'algorithm'
                   IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14','corp-residency-v15','corp-residency-v16','corp-residency-v17'))
                 AND score.ruleset_id=%s
                 AND score.feature_breakdown->>'disposition' IN ('resident_candidate','potential_resident'))
             AND NOT COALESCE(correlation.eligible_for_assessment
               AND correlation.affected_corporation_id IS DISTINCT FROM loss.owner_corporation_id,false)
           GROUP BY loss.owner_corporation_id,corporation.name
           ORDER BY max(loss.occurred_at) DESC,loss.owner_corporation_id""",
        (ruleset_id, system_id, cutoff, ruleset_id, cutoff,
         DEFAULT_RESIDENCY_CONFIG.version,
         ruleset_id),
    )
    return [
        {
            "corporation_id": row[0], "corporation_name": row[1],
            "structure_loss_count": row[2], "first_loss_at": row[3],
            "last_loss_at": row[4], "tier_1_losses": row[5],
            "tier_2_losses": row[6],
        }
        for row in cursor.fetchall()
    ]


def _serialize_score_row(row: tuple[Any, ...]) -> dict[str, Any]:
    feature_breakdown = row[4]
    observed = feature_breakdown["evidence"]["observed_activity"]
    limitations = feature_breakdown["evidence"]["observation_limitations"]
    persistence = feature_breakdown["evidence"]["persistence"]
    conflict = feature_breakdown["evidence"].get("resident_conflict", {})
    eviction = feature_breakdown["evidence"].get("eviction_assessment", {})
    return {
        "corporation_id": row[0],
        "corporation_name": row[1],
        "score": row[2],
        "confidence": row[3],
        "disposition": feature_breakdown["disposition"],
        "active_days": observed["active_days"],
        "active_weeks": observed["active_weeks"],
        "unique_pilots": observed["unique_pilots"],
        "local_losses": observed["local_losses"],
        "coverage": limitations["coverage_ratio"],
        "persistence": persistence,
        "resident_conflict": {
            "opposing_events": conflict.get("opposing_events", 0),
            "opposing_days": conflict.get("opposing_days", 0),
            "conflict_share": conflict.get("conflict_share", 0.0),
            "filter_applied": feature_breakdown["evidence"].get(
                "resident_conflict_filter_applied", False
            ),
        },
        "eviction_assessment": {
            "status": eviction.get("status"),
            "confidence": eviction.get("confidence"),
            "last_assessed_at": eviction.get("last_assessed_at"),
        },
        "limitations": {
            "coverage_below_recommended": limitations["coverage_below_recommended"],
            "absence_is_not_evidence_of_absence": limitations["absence_is_not_evidence_of_absence"],
        },
        "computed_at": row[5],
        **({"residency_evidence": feature_breakdown["evidence"]}
           if feature_breakdown["evidence"].get("algorithm") in {"corp-residency-v12", "corp-residency-v13", "corp-residency-v14", "corp-residency-v15", "corp-residency-v16", "corp-residency-v17"} else {}),
        "alliance": (
            {"alliance_id": row[6], "alliance_name": row[7]}
            if row[6] is not None
            else None
        ),
    }


def _load_activity_timeline(
    cursor: Any, *, system_id: int, corporation_ids: list[int],
    start_day: date, observed_at: datetime,
) -> dict[int, list[date]]:
    """Combine retained daily history and ingested facts without double-counting days."""
    if not corporation_ids:
        return {}
    cursor.execute(
        """SELECT corporation_id,array_agg(day ORDER BY day)
           FROM (
             SELECT corporation_id,day FROM corp_system_daily
             WHERE solar_system_id=%s AND corporation_id=ANY(%s)
               AND day BETWEEN %s AND %s
             UNION
             SELECT COALESCE(participant.event_corporation_id,participant.corporation_id),
                    (killmail.occurred_at AT TIME ZONE 'UTC')::date
             FROM killmails AS killmail
             JOIN killmail_participants AS participant USING(killmail_id,occurred_at)
             WHERE killmail.solar_system_id=%s
               AND killmail.occurred_at >= %s::date
               AND killmail.occurred_at <= %s
               AND COALESCE(participant.event_corporation_id,participant.corporation_id)=ANY(%s)
           ) AS observed_days
           GROUP BY corporation_id""",
        (system_id, corporation_ids, start_day, observed_at.date(),
         system_id, start_day, observed_at, corporation_ids),
    )
    return {row[0]: row[1] for row in cursor.fetchall()}


def _load_candidate_activity_metadata(
    cursor: Any,
    *,
    system_id: int,
    as_of: date | None,
    corporation_ids: list[int],
) -> dict[int, dict[str, Any]]:
    """Summarize public local timing and latest activity for displayed candidates."""
    if as_of is None or not corporation_ids:
        return {}
    first_day = as_of - timedelta(days=DEFAULT_RESIDENCY_CONFIG.window_days - 1)
    cursor.execute(
        """WITH resident_events AS (
                 SELECT DISTINCT COALESCE(participant.event_corporation_id,participant.corporation_id) AS corporation_id,
                        killmail.killmail_id,killmail.occurred_at
                 FROM killmails AS killmail
                 JOIN killmail_participants AS participant USING(killmail_id,occurred_at)
                 WHERE killmail.solar_system_id=%s
                   AND killmail.occurred_at >= %s AND killmail.occurred_at < %s
                   AND COALESCE(participant.event_corporation_id,participant.corporation_id)=ANY(%s)
               )
               SELECT corporation_id,
                      array_agg(EXTRACT(HOUR FROM occurred_at AT TIME ZONE 'UTC')::integer),
                      max(occurred_at)
               FROM resident_events GROUP BY corporation_id""",
        (system_id, first_day, as_of + timedelta(days=1), corporation_ids),
    )
    metadata: dict[int, dict[str, Any]] = {}
    for corporation_id, hours, last_active_at in cursor.fetchall():
        window = infer_activity_window(hours)
        metadata[corporation_id] = {
            "last_active_at": last_active_at,
            "activity_window": (
                {
                "timezone": window.timezone,
                "start_hour_utc": window.start_hour_utc,
                "end_hour_utc": window.end_hour_utc,
                "observed_events": window.observed_events,
                }
                if window is not None else None
            ),
        }
    return metadata


def _load_recent_interactions(
    cursor: Any, *, system_id: int, observed_at: datetime
) -> list[dict[str, Any]]:
    """Return public combat in the 24 hours before this request."""
    window_start = observed_at - timedelta(hours=24)
    cursor.execute(
        """WITH recent_events AS (
                 SELECT COALESCE(
                          (SELECT COALESCE(p.event_corporation_id,p.corporation_id)
                           FROM killmail_participants AS p
                           WHERE (p.killmail_id,p.occurred_at)=(killmail.killmail_id,killmail.occurred_at)
                             AND p.role='final_blow'
                           ORDER BY p.participant_index LIMIT 1),
                          (SELECT COALESCE(p.event_corporation_id,p.corporation_id)
                           FROM killmail_participants AS p
                           WHERE (p.killmail_id,p.occurred_at)=(killmail.killmail_id,killmail.occurred_at)
                             AND p.role='attacker'
                           ORDER BY p.participant_index LIMIT 1),
                          (SELECT COALESCE(p.event_corporation_id,p.corporation_id)
                           FROM killmail_participants AS p
                           WHERE (p.killmail_id,p.occurred_at)=(killmail.killmail_id,killmail.occurred_at)
                             AND p.role='victim'
                           LIMIT 1),0) AS corporation_id,
                        killmail.killmail_id,killmail.occurred_at,killmail.occurred_at::date AS day
                 FROM killmails AS killmail
                 WHERE killmail.solar_system_id=%s
                   AND killmail.occurred_at >= %s AND killmail.occurred_at <= %s
               )
               SELECT recent_events.corporation_id,corporation.name,corporation.alliance_id,alliance.name,
                      count(DISTINCT (recent_events.killmail_id,recent_events.occurred_at)),
                      count(DISTINCT recent_events.day),max(recent_events.occurred_at),
                      array_agg(recent_events.killmail_id ORDER BY recent_events.occurred_at DESC),
                      jsonb_agg(jsonb_build_object(
                        'killmail_id', recent_events.killmail_id,
                        'occurred_at', recent_events.occurred_at,
                        'victim_name', victim_character.name,
                        'victim_corporation_name', victim_corporation.name,
                        'ship_name', victim_ship.type_name,
                        'ship_type_id', victim.ship_type_id,
                        'final_blow_name', final_blow_character.name,
                        'final_blow_corporation_name', final_blow_corporation.name,
                        'final_blow_ship_name', final_blow_ship.type_name,
                        'total_value', COALESCE(killmail.total_value_isk, NULLIF(killmail.raw_json->'zkb'->>'totalValue', '')::numeric, NULLIF(killmail.raw_json->>'totalValue', '')::numeric)
                      ) ORDER BY recent_events.occurred_at DESC)
               FROM recent_events
               JOIN killmails AS killmail ON (killmail.killmail_id,killmail.occurred_at)=(recent_events.killmail_id,recent_events.occurred_at)
               LEFT JOIN killmail_participants AS victim ON (victim.killmail_id,victim.occurred_at)=(recent_events.killmail_id,recent_events.occurred_at) AND victim.role='victim'
               LEFT JOIN characters AS victim_character ON victim_character.character_id=victim.character_id
               LEFT JOIN corporations AS victim_corporation ON victim_corporation.corporation_id=COALESCE(victim.event_corporation_id,victim.corporation_id)
               LEFT JOIN eve_type_classifications AS victim_ship ON victim_ship.type_id=victim.ship_type_id
               LEFT JOIN LATERAL (
                 SELECT participant.* FROM killmail_participants AS participant
                 WHERE (participant.killmail_id,participant.occurred_at)=(recent_events.killmail_id,recent_events.occurred_at)
                   AND participant.role='final_blow'
                 LIMIT 1
               ) AS final_blow ON TRUE
               LEFT JOIN characters AS final_blow_character ON final_blow_character.character_id=final_blow.character_id
               LEFT JOIN corporations AS final_blow_corporation ON final_blow_corporation.corporation_id=COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
               LEFT JOIN eve_type_classifications AS final_blow_ship ON final_blow_ship.type_id=final_blow.ship_type_id
               LEFT JOIN corporations AS corporation ON corporation.corporation_id=recent_events.corporation_id
               LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
               GROUP BY recent_events.corporation_id,corporation.name,corporation.alliance_id,alliance.name
               ORDER BY max(recent_events.occurred_at) DESC,count(DISTINCT recent_events.day) DESC,
                      count(DISTINCT (recent_events.killmail_id,recent_events.occurred_at)) DESC,
                        recent_events.corporation_id""",
        (system_id, window_start, observed_at),
    )
    return [
        {"corporation_id": row[0], "corporation_name": row[1],
         "alliance": ({"alliance_id": row[2], "alliance_name": row[3]} if row[2] is not None else None),
         "opposing_killmails": row[4], "interaction_days": row[5],
         "latest_interaction_at": row[6], "killmail_ids": row[7], "killmails": row[8]}
        for row in cursor.fetchall()
    ]
