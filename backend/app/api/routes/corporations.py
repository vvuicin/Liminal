"""Public corporation selection and identity, separate from local residency."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from urllib.error import URLError

from fastapi import APIRouter, HTTPException, Query, Response

from app.api.routes.systems import (
    _load_candidate_activity_metadata,
    _load_possible_past_residents,
    _serialize_score_row,
    connect_database,
)
from app.esi.client import EsiCircuitOpen, EsiClient, EsiResponseError
from app.history.window import public_history_cutoff
from app.identity.profiles import load_public_profile
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG

router = APIRouter()
esi_client = EsiClient()
SUGGESTION_LIMIT = 20


@router.get("/corporations/suggest")
def suggest_corporations(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Offer locally known name and ticker prefixes without calling ESI per keystroke."""
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Enter at least two characters")
    literal = query.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    prefix = f"{literal}%"
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT corporation.corporation_id,corporation.name,profile.ticker
               FROM corporations AS corporation
               LEFT JOIN corporation_public_profiles AS profile USING(corporation_id)
               WHERE corporation.corporation_id >= 2000000
                 AND (lower(corporation.name) LIKE %s OR lower(profile.ticker) LIKE %s)
               ORDER BY CASE WHEN lower(corporation.name)=lower(%s) THEN 0
                             WHEN lower(corporation.name) LIKE %s THEN 1 ELSE 2 END,
                        lower(corporation.name),corporation.corporation_id
               LIMIT %s""",
            (prefix, prefix, query, prefix, SUGGESTION_LIMIT + 1),
        )
        rows = cursor.fetchall()
    return {
        "matches": [{"corporation_id": row[0], "name": row[1],
                     "ticker": row[2], "source": "local"}
                    for row in rows[:SUGGESTION_LIMIT]],
        "has_more": len(rows) > SUGGESTION_LIMIT,
    }


@router.get("/corporations/search")
def search_corporations(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Find cached identities first; consult ESI only for an exact name miss."""
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Enter at least two characters")
    if query.isdecimal():
        corporation_id = int(query)
        if corporation_id < 2_000_000:
            raise HTTPException(status_code=422, detail="NPC corporations are outside Corporation Search")
        with connect_database() as connection, connection.cursor() as cursor:
            cursor.execute(
                """SELECT corporation.name,profile.ticker
                   FROM corporations AS corporation
                   LEFT JOIN corporation_public_profiles AS profile USING(corporation_id)
                   WHERE corporation.corporation_id=%s""",
                (corporation_id,),
            )
            row = cursor.fetchone()
        return {"matches": [{"corporation_id": corporation_id,
                             "name": row[0] if row else None,
                             "ticker": row[1] if row else None,
                             "source": "local" if row else "id"}],
                "lookup_status": "local" if row else "id"}
    # Escape LIKE metacharacters so a name fragment remains a literal search.
    literal = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT corporation.corporation_id,corporation.name,profile.ticker
               FROM corporations AS corporation
               LEFT JOIN corporation_public_profiles AS profile USING(corporation_id)
               WHERE corporation.corporation_id >= 2000000
                 AND (lower(corporation.name) LIKE lower(%s)
                   OR lower(profile.ticker)=lower(%s))
               ORDER BY CASE
                 WHEN lower(corporation.name)=lower(%s) THEN 0
                 WHEN lower(profile.ticker)=lower(%s) THEN 1
                 WHEN lower(corporation.name) LIKE lower(%s) THEN 2
                 ELSE 3 END,
                 lower(corporation.name),corporation.corporation_id
               LIMIT 20""",
            (f"%{literal}%", query, query, query, f"{literal}%"),
        )
        rows = cursor.fetchall()
    local_matches = [
        {"corporation_id": row[0], "name": row[1], "ticker": row[2], "source": "local"}
        for row in rows
    ]
    if any(row["name"] and row["name"].casefold() == query.casefold() for row in local_matches):
        return {"matches": local_matches, "lookup_status": "local"}
    try:
        resolved = esi_client.resolve_ids([query])
    except (EsiCircuitOpen, EsiResponseError, URLError, TimeoutError, OSError, TypeError):
        return {"matches": local_matches,
                "lookup_status": "local_public_unavailable" if local_matches else "unavailable"}
    matches = [
        {"corporation_id": item["id"], "name": item["name"],
         "ticker": None, "source": "exact_public"}
        for item in resolved.get("corporations", [])
        if isinstance(item, dict) and isinstance(item.get("id"), int)
        and item["id"] >= 2_000_000 and isinstance(item.get("name"), str)
        and item["name"].casefold() == query.casefold()
    ]
    seen = {row["corporation_id"] for row in matches}
    combined = matches + [row for row in local_matches if row["corporation_id"] not in seen]
    return {"matches": combined[:20],
            "lookup_status": "exact_public" if matches else "local" if local_matches else "not_found"}


@router.get("/corporations/{corporation_id}/profile")
def corporation_profile(corporation_id: int) -> dict[str, Any]:
    if corporation_id < 2_000_000:
        raise HTTPException(status_code=422, detail="NPC corporations are outside Corporation Search")
    try:
        with connect_database() as connection:
            return load_public_profile(connection, corporation_id, esi_client)
    except EsiResponseError as error:
        if error.status == 404:
            raise HTTPException(status_code=404, detail="Corporation not found") from error
        raise


@router.get("/corporations/{corporation_id}")
def corporation_report(corporation_id: int, response: Response) -> dict[str, Any]:
    """Reverse the published active projection in one consistent local snapshot."""
    if corporation_id < 2_000_000:
        raise HTTPException(status_code=422, detail="NPC corporations are outside Corporation Search")
    response.headers["Cache-Control"] = "no-store"
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cutoff = public_history_cutoff(connection)
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        ruleset_id = cursor.fetchone()[0]
        cursor.execute(
            """SELECT corporation.name,corporation.alliance_id,alliance.name
               FROM corporations AS corporation
               LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
               WHERE corporation.corporation_id=%s""",
            (corporation_id,),
        )
        identity = cursor.fetchone()
        cursor.execute(
            """SELECT score.corporation_id,corporation.name,score.score,score.confidence,
                      score.feature_breakdown,score.computed_at,
                      corporation.alliance_id,alliance.name,score.config_version,
                      system.solar_system_id,system.j_name
               FROM corp_residency_scores AS score
               JOIN wormhole_systems AS system USING(solar_system_id)
               LEFT JOIN corporations AS corporation USING(corporation_id)
               LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
               WHERE score.corporation_id=%s AND score.ruleset_id=%s
                 AND system.residency_inference_allowed
                 AND (score.config_version=%s OR score.feature_breakdown->'evidence'->>'algorithm'
                   IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14',
                       'corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18'))
                 AND score.feature_breakdown->>'disposition'
                   IN ('resident_candidate','potential_resident')
                 AND (COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'active_days')::integer,0) >= 3
                   OR score.feature_breakdown->'evidence'->>'algorithm'
                     IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14',
                         'corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18'))
               ORDER BY score.score DESC,system.j_name""",
            (corporation_id, ruleset_id, DEFAULT_RESIDENCY_CONFIG.version),
        )
        score_rows = cursor.fetchall()
        current: list[dict[str, Any]] = []
        potential: list[dict[str, Any]] = []
        for row in score_rows:
            score = _serialize_score_row(row)
            as_of_text = row[4].get("as_of")
            metadata = _load_candidate_activity_metadata(
                cursor, system_id=row[9],
                as_of=date.fromisoformat(as_of_text) if as_of_text else None,
                corporation_ids=[corporation_id],
            ).get(corporation_id, {})
            score.update({
                "solar_system_id": row[9], "j_name": row[10],
                "system_url": f"/?system={row[10]}",
                "activity_window": metadata.get("activity_window"),
                "last_active_at": metadata.get("last_active_at"),
            })
            (current if score["disposition"] == "resident_candidate" else potential).append(score)
        observed_at = datetime.now(UTC)
        cursor.execute("SELECT max(day) FROM archive_import_runs WHERE status='completed'")
        has_completed_archive = cursor.fetchone()[0] is not None
        # Match System Search: a current assessment suppresses a past summary
        # even when its card is hidden by the display eligibility filter.
        cursor.execute(
            """SELECT solar_system_id FROM corp_residency_scores
               WHERE corporation_id=%s AND ruleset_id=%s
                 AND feature_breakdown->>'disposition'
                   IN ('resident_candidate','potential_resident')""",
            (corporation_id, ruleset_id),
        )
        current_system_ids = {row[0] for row in cursor.fetchall()}
        cursor.execute(
            """SELECT history.solar_system_id,system.j_name,
                      GREATEST(history.valid_from,%s::date::timestamptz),history.valid_to,
                      GREATEST(history.first_observed_at,%s::date::timestamptz),
                      history.last_observed_at,history.status,history.confidence,
                      history.summary_evidence,history.departure_reason,
                      history.departure_evidence,history.last_evaluated_covered_day,
                      history.config_version,
                      (history.valid_from <= %s::date OR EXISTS(
                        SELECT 1 FROM corp_system_daily AS daily
                        WHERE daily.solar_system_id=history.solar_system_id
                          AND daily.corporation_id=history.entity_id AND daily.day=%s::date
                          AND cardinality(daily.active_pilot_ids)>0
                          AND daily.kills+daily.losses>0))
               FROM residency_history AS history
               JOIN wormhole_systems AS system USING(solar_system_id)
               WHERE history.entity_type='corporation' AND history.entity_id=%s
                 AND history.ruleset_id=%s
                 AND (history.valid_to IS NULL OR history.valid_to >= %s::date)
               ORDER BY history.valid_from DESC,history.history_id""",
            (cutoff, cutoff, cutoff, cutoff, corporation_id, ruleset_id, cutoff),
        )
        history = [{
            "solar_system_id": row[0], "j_name": row[1],
            "system_url": f"/?system={row[1]}",
            "valid_from": row[2], "valid_to": row[3],
            "first_observed_at": row[4], "last_observed_at": row[5],
            "status": row[6], "confidence": row[7],
            "evidence": {**(row[8] or {}), **({"window_limited": True} if row[13] else {})},
            "departure_reason": row[9], "departure_evidence": row[10],
            "last_evaluated_covered_day": row[11], "config_version": row[12],
        } for row in cursor.fetchall()]
        latest_history: dict[int, dict[str, Any]] = {}
        for episode in history:
            latest_history.setdefault(episode["solar_system_id"], episode)
        past = [episode for system_id, episode in latest_history.items()
                if system_id not in current_system_ids
                and episode["status"] in {"likely_moved_out", "likely_evicted"}]
        cursor.execute(
            """SELECT DISTINCT system.solar_system_id,system.j_name
               FROM structure_loss_events AS loss
               JOIN wormhole_systems AS system USING(solar_system_id)
               WHERE loss.owner_corporation_id=%s AND loss.occurred_at >= %s::date
                 AND system.residency_inference_allowed
               ORDER BY system.j_name""",
            (corporation_id, cutoff),
        )
        possible_systems = cursor.fetchall()
        possible = []
        for system_id, j_name in possible_systems:
            owner = next(
                (item for item in _load_possible_past_residents(
                    cursor, system_id=system_id, ruleset_id=ruleset_id, cutoff=cutoff,
                ) if item["corporation_id"] == corporation_id),
                None,
            )
            if owner:
                possible.append({**owner, "solar_system_id": system_id,
                                 "j_name": j_name, "system_url": f"/?system={j_name}",
                                 "status": "possible_past_resident"})
        cursor.execute(
            """SELECT activity.solar_system_id,system.j_name,
                      array_agg(activity.day ORDER BY activity.day)
               FROM (
                 SELECT solar_system_id,day FROM corp_system_daily
                 WHERE corporation_id=%s AND day >= %s AND day <= %s
                 UNION
                 SELECT killmail.solar_system_id,
                        (killmail.occurred_at AT TIME ZONE 'UTC')::date
                 FROM killmail_participants AS participant
                 JOIN killmails AS killmail
                   ON (killmail.killmail_id,killmail.occurred_at)=
                      (participant.killmail_id,participant.occurred_at)
                 WHERE participant.occurred_at >= %s::date
                   AND participant.occurred_at <= %s
                   AND COALESCE(participant.event_corporation_id,
                                participant.corporation_id)=%s
               ) AS activity
               JOIN wormhole_systems AS system USING(solar_system_id)
               GROUP BY activity.solar_system_id,system.j_name""",
            (corporation_id, cutoff, observed_at.date(), cutoff, observed_at,
             corporation_id),
        )
        activity_by_system = {row[0]: (row[1], row[2]) for row in cursor.fetchall()}
        cursor.execute(
            """SELECT loss.solar_system_id,system.j_name,
                      array_agg(DISTINCT (loss.occurred_at AT TIME ZONE 'UTC')::date),
                      array_agg(DISTINCT (loss.occurred_at AT TIME ZONE 'UTC')::date)
                        FILTER (WHERE loss.owner_corporation_id=%s)
               FROM structure_loss_events AS loss
               JOIN wormhole_systems AS system USING(solar_system_id)
               LEFT JOIN structure_loss_correlations AS correlation
                 ON correlation.killmail_id=loss.killmail_id
                AND correlation.ruleset_id=%s
               WHERE loss.occurred_at >= %s::date AND loss.occurred_at <= %s
                 AND loss.structure_tier IN ('high_residency','medium_utility')
                 AND (loss.owner_corporation_id=%s
                   OR correlation.affected_corporation_id=%s
                   OR correlation.rationale->'affected_corporation_ids' @> jsonb_build_array(%s::bigint))
               GROUP BY loss.solar_system_id,system.j_name""",
            (corporation_id, ruleset_id, cutoff, observed_at,
             corporation_id, corporation_id, corporation_id),
        )
        losses_by_system = {row[0]: (row[1], sorted(row[2]), sorted(row[3] or []))
                            for row in cursor.fetchall()}
        timeline_entries: dict[int, tuple[str, str, int]] = {}
        for rank, status, entries in (
            (0, "resident_candidate", current),
            (1, "potential_resident", potential),
            (2, None, past),
            (3, "possible_past_resident", possible),
        ):
            for entry in entries:
                system_id = entry["solar_system_id"]
                timeline_entries.setdefault(system_id, (
                    entry["j_name"], status or entry["status"], rank,
                ))
        for system_id, (j_name, _days) in activity_by_system.items():
            timeline_entries.setdefault(system_id, (j_name, "observed_activity", 4))
        for system_id, (j_name, _days, _owned_days) in losses_by_system.items():
            timeline_entries.setdefault(system_id, (j_name, "observed_activity", 4))
        timeline_systems = [{
            "solar_system_id": system_id, "j_name": j_name,
            "system_url": f"/?system={j_name}", "status": status,
            "active_days": activity_by_system.get(system_id, (None, []))[1],
            "structure_loss_days": losses_by_system.get(system_id, (None, [], []))[1],
            "owned_structure_loss_days": losses_by_system.get(system_id, (None, [], []))[2],
        } for system_id, (j_name, status, rank) in sorted(
            timeline_entries.items(),
            key=lambda item: (item[1][2], item[1][0]),
        )]
        timeline_start = cutoff if has_completed_archive else min(
            (day for entry in timeline_systems
             for day in (*entry["active_days"], *entry["structure_loss_days"])),
            default=observed_at.date(),
        )
    return {
        "ruleset_id": ruleset_id, "corporation_id": corporation_id,
        "corporation_name": identity[0] if identity else None,
        "alliance": ({"alliance_id": identity[1], "alliance_name": identity[2]}
                     if identity and identity[1] else None),
        "history_cutoff": cutoff,
        "activity_timeline": {"start_day": timeline_start,
                              "end_day": observed_at.date(), "systems": timeline_systems},
        "current_resident_systems": current,
        "potential_resident_systems": potential,
        "past_resident_systems": past,
        "possible_past_resident_systems": possible,
        "history": history,
        "limitations": ["Public killmails are incomplete; absence needs reconciled archive coverage."],
    }
