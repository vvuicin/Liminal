"""Public corporation selection and identity, separate from local residency."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.error import URLError

from fastapi import APIRouter, HTTPException, Query, Response

from app.activity.time_windows import infer_activity_window
from app.api.routes.systems import (
    _load_candidate_activity_metadata,
    _load_possible_past_residents,
    _load_structure_losses,
    _serialize_score_row,
    connect_database,
)
from app.esi.client import EsiCircuitOpen, EsiClient, EsiResponseError
from app.history.window import public_history_cutoff
from app.identity.profiles import load_public_profile
from app.identity.zkill_stats import load_zkill_combat_profile
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG

router = APIRouter()
esi_client = EsiClient()
SUGGESTION_LIMIT = 20
RECENT_ACTIVITY_LIMIT = 24
ACTIVITY_PROFILE_DAYS = 90
TOP_PILOT_LIMIT = 10
TOP_SHIP_LIMIT = 10
TOP_FRIEND_LIMIT = 10
MIN_SHARED_FRIEND_KILLMAILS = 10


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
            return {"matches": [], "lookup_status": "not_found"}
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


def _load_corporation_recent_activity(
    cursor: Any, *, corporation_id: int, observed_at: datetime,
) -> tuple[list[dict[str, Any]], int]:
    """Return each public J-space kill involving this corporation in the last 24 hours."""
    cursor.execute(
        """WITH recent AS (
             SELECT killmail.killmail_id,killmail.occurred_at,killmail.solar_system_id,
                    count(*) OVER () AS total_count
             FROM killmails AS killmail
             WHERE killmail.occurred_at >= %s AND killmail.occurred_at <= %s
               AND EXISTS (
                 SELECT 1 FROM killmail_participants AS participant
                 WHERE (participant.killmail_id,participant.occurred_at)=
                       (killmail.killmail_id,killmail.occurred_at)
                   AND COALESCE(participant.event_corporation_id,
                                participant.corporation_id)=%s)
             ORDER BY killmail.occurred_at DESC,killmail.killmail_id DESC
             LIMIT %s
           )
           SELECT recent.killmail_id,recent.occurred_at,system.j_name,recent.total_count,
                  victim_character.name,victim_corporation.name,victim_ship.type_name,
                  victim.ship_type_id,final_blow_character.name,
                  final_blow_corporation.name,final_blow_ship.type_name,
                  COALESCE(killmail.total_value_isk,
                    NULLIF(killmail.raw_json->'zkb'->>'totalValue', '')::numeric,
                    NULLIF(killmail.raw_json->>'totalValue', '')::numeric),
                  COALESCE(victim.event_corporation_id,victim.corporation_id),
                  COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
           FROM recent
           JOIN killmails AS killmail ON (killmail.killmail_id,killmail.occurred_at)=
             (recent.killmail_id,recent.occurred_at)
           JOIN wormhole_systems AS system ON system.solar_system_id=recent.solar_system_id
           LEFT JOIN killmail_participants AS victim
             ON (victim.killmail_id,victim.occurred_at)=
                (recent.killmail_id,recent.occurred_at) AND victim.role='victim'
           LEFT JOIN characters AS victim_character
             ON victim_character.character_id=victim.character_id
           LEFT JOIN corporations AS victim_corporation
             ON victim_corporation.corporation_id=
               COALESCE(victim.event_corporation_id,victim.corporation_id)
           LEFT JOIN eve_type_classifications AS victim_ship
             ON victim_ship.type_id=victim.ship_type_id
           LEFT JOIN LATERAL (
             SELECT participant.* FROM killmail_participants AS participant
             WHERE (participant.killmail_id,participant.occurred_at)=
                   (recent.killmail_id,recent.occurred_at)
               AND participant.role='final_blow'
             ORDER BY participant.participant_index LIMIT 1
           ) AS final_blow ON TRUE
           LEFT JOIN characters AS final_blow_character
             ON final_blow_character.character_id=final_blow.character_id
           LEFT JOIN corporations AS final_blow_corporation
             ON final_blow_corporation.corporation_id=
               COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
           LEFT JOIN eve_type_classifications AS final_blow_ship
             ON final_blow_ship.type_id=final_blow.ship_type_id
           ORDER BY recent.occurred_at DESC,recent.killmail_id DESC""",
        (observed_at - timedelta(hours=24), observed_at,
         corporation_id, RECENT_ACTIVITY_LIMIT),
    )
    rows = cursor.fetchall()
    return ([{
        "killmail_id": row[0], "occurred_at": row[1], "system_name": row[2],
        "victim_name": row[4], "victim_corporation_name": row[5],
        "victim_corporation_id": row[12],
        "ship_name": row[6], "ship_type_id": row[7],
        "final_blow_name": row[8], "final_blow_corporation_name": row[9],
        "final_blow_corporation_id": row[13],
        "final_blow_ship_name": row[10], "total_value": row[11],
    } for row in rows], rows[0][3] if rows else 0)


def _load_corporation_friends(
    cursor: Any, *, corporation_id: int, observed_at: datetime,
) -> list[dict[str, Any]]:
    """Rank player corporations observed on the same attacker-side killmails."""
    start = observed_at - timedelta(days=ACTIVITY_PROFILE_DAYS)
    cursor.execute(
        """WITH viewed_kills AS (
             SELECT DISTINCT killmail_id,occurred_at
             FROM killmail_participants
             WHERE occurred_at >= %s AND occurred_at <= %s
               AND role IN ('attacker','final_blow')
               AND COALESCE(event_corporation_id,corporation_id)=%s
           ), shared_kills AS (
             SELECT DISTINCT other.killmail_id,other.occurred_at,
                    COALESCE(other.event_corporation_id,other.corporation_id)
                      AS friend_corporation_id
             FROM viewed_kills AS viewed
             JOIN killmail_participants AS other
               ON (other.killmail_id,other.occurred_at)=
                  (viewed.killmail_id,viewed.occurred_at)
             WHERE other.occurred_at >= %s AND other.occurred_at <= %s
               AND other.role IN ('attacker','final_blow')
               AND COALESCE(other.event_corporation_id,other.corporation_id)>=2000000
               AND COALESCE(other.event_corporation_id,other.corporation_id)<>%s
           )
           SELECT shared.friend_corporation_id,corporation.name,
                  count(*) AS shared_killmail_count,max(shared.occurred_at) AS last_shared_at
           FROM shared_kills AS shared
           LEFT JOIN corporations AS corporation
             ON corporation.corporation_id=shared.friend_corporation_id
           GROUP BY shared.friend_corporation_id,corporation.name
           HAVING count(*) >= %s
           ORDER BY shared_killmail_count DESC,last_shared_at DESC,
                    shared.friend_corporation_id
           LIMIT %s""",
        (start, observed_at, corporation_id, start, observed_at,
         corporation_id, MIN_SHARED_FRIEND_KILLMAILS, TOP_FRIEND_LIMIT),
    )
    return [{
        "corporation_id": row[0], "name": row[1],
        "shared_killmail_count": row[2], "last_shared_at": row[3],
    } for row in cursor.fetchall()]


def _load_corporation_activity_profile(
    cursor: Any, *, corporation_id: int, observed_at: datetime,
) -> dict[str, Any]:
    """Infer timing from retained J-space combat; rank pilots and ships over 90 days."""
    start = observed_at - timedelta(days=ACTIVITY_PROFILE_DAYS)
    cursor.execute(
        """SELECT array_agg(event.hour_utc),
                  max(event.occurred_at)
           FROM (
             SELECT DISTINCT participant.killmail_id,participant.occurred_at,
                    EXTRACT(HOUR FROM participant.occurred_at AT TIME ZONE 'UTC')::integer AS hour_utc
             FROM killmail_participants AS participant
             WHERE participant.occurred_at <= %s
               AND COALESCE(participant.event_corporation_id,
                            participant.corporation_id)=%s
           ) AS event""",
        (observed_at, corporation_id),
    )
    hours, latest_active_at = cursor.fetchone()
    hours = hours or []
    window = infer_activity_window(hours)
    cursor.execute(
        """SELECT participant.character_id,character.name,
                  count(DISTINCT (participant.killmail_id,participant.occurred_at)) AS killmail_count,
                  count(DISTINCT (participant.occurred_at AT TIME ZONE 'UTC')::date) AS active_days,
                  max(participant.occurred_at) AS last_active_at
           FROM killmail_participants AS participant
           LEFT JOIN characters AS character USING(character_id)
           WHERE participant.occurred_at >= %s AND participant.occurred_at <= %s
             AND COALESCE(participant.event_corporation_id,
                          participant.corporation_id)=%s
             AND participant.character_id IS NOT NULL
           GROUP BY participant.character_id,character.name
           ORDER BY killmail_count DESC,active_days DESC,last_active_at DESC,
                    participant.character_id
           LIMIT %s""",
        (start, observed_at, corporation_id, TOP_PILOT_LIMIT),
    )
    pilots = cursor.fetchall()
    cursor.execute(
        """SELECT participant.ship_type_id,ship.type_name,
                  count(DISTINCT (participant.killmail_id,participant.occurred_at)) AS killmail_count,
                  count(DISTINCT (participant.occurred_at AT TIME ZONE 'UTC')::date) AS active_days,
                  max(participant.occurred_at) AS last_active_at
           FROM killmail_participants AS participant
           JOIN eve_type_classifications AS ship ON ship.type_id=participant.ship_type_id
           WHERE participant.occurred_at >= %s AND participant.occurred_at <= %s
             AND COALESCE(participant.event_corporation_id,
                          participant.corporation_id)=%s
             AND ship.category_id=6 AND NOT ship.is_pod
           GROUP BY participant.ship_type_id,ship.type_name
           ORDER BY killmail_count DESC,active_days DESC,last_active_at DESC,
                    participant.ship_type_id
           LIMIT %s""",
        (start, observed_at, corporation_id, TOP_SHIP_LIMIT),
    )
    ships = cursor.fetchall()
    cursor.execute(
        """SELECT max(day) FROM corp_system_daily
           WHERE corporation_id=%s AND encounters>0""",
        (corporation_id,),
    )
    retained_last_active_day = cursor.fetchone()[0]
    # Today's live killmails may not have a completed daily aggregate yet.
    exact_day = latest_active_at.date() if latest_active_at else None
    last_active_day = max(filter(None, (exact_day, retained_last_active_day)), default=None)
    last_active_at = (latest_active_at if exact_day == last_active_day else None)
    return {
        "lookback_days": ACTIVITY_PROFILE_DAYS,
        "last_active_at": last_active_at,
        "last_active_day": last_active_day,
        "activity_window": ({
            "timezone": window.timezone,
            "start_hour_utc": window.start_hour_utc,
            "end_hour_utc": window.end_hour_utc,
            "observed_events": window.observed_events,
        } if window else None),
        "top_pilots": [{
            "character_id": row[0], "name": row[1],
            "killmail_count": row[2], "active_days": row[3],
            "last_active_at": row[4],
        } for row in pilots[:TOP_PILOT_LIMIT]],
        "top_ships": [{
            "ship_type_id": row[0], "name": row[1],
            "killmail_count": row[2], "active_days": row[3],
            "last_active_at": row[4],
        } for row in ships[:TOP_SHIP_LIMIT]],
        "friends": _load_corporation_friends(
            cursor, corporation_id=corporation_id, observed_at=observed_at,
        ),
    }


@router.get("/corporations/{corporation_id}/recent-activity")
def corporation_recent_activity(corporation_id: int, response: Response) -> dict[str, Any]:
    if corporation_id < 2_000_000:
        raise HTTPException(status_code=422, detail="NPC corporations are outside Corporation Search")
    observed_at = datetime.now(UTC)
    with connect_database() as connection, connection.cursor() as cursor:
        activity, total = _load_corporation_recent_activity(
            cursor, corporation_id=corporation_id, observed_at=observed_at,
        )
    response.headers["Cache-Control"] = "no-store"
    return {
        "recent_activity": activity, "recent_activity_total": total,
        "recent_activity_as_of": observed_at.isoformat().replace("+00:00", "Z"),
    }


@router.get("/corporations/{corporation_id}/combat-profile")
def corporation_combat_profile(corporation_id: int, response: Response) -> dict[str, Any]:
    """Optional all-space combat summary from zKillboard, separate from local residency."""
    if corporation_id < 2_000_000:
        raise HTTPException(status_code=422, detail="NPC corporations are outside Corporation Search")
    stats = load_zkill_combat_profile(corporation_id)
    response.headers["Cache-Control"] = "public, max-age=600" if stats else "public, max-age=60"
    if stats is None:
        return {"status": "unavailable", "source": "zKillboard", "corporation_id": corporation_id}
    return {
        "status": "available", "source": "zKillboard", "corporation_id": corporation_id,
        "snuggly_ratio": 100 - stats["danger_ratio"], **stats,
    }


def load_corporation_residency_rows(cursor: Any, corporation_ids: list[int], ruleset_id: str):
    """Read the published occupancy rows shared by reports and Favorites."""
    cursor.execute(
        """SELECT score.corporation_id,corporation.name,score.score,score.confidence,
                  score.feature_breakdown,score.computed_at,
                  corporation.alliance_id,alliance.name,score.config_version,
                  system.solar_system_id,system.j_name
           FROM corp_residency_scores AS score
           JOIN wormhole_systems AS system USING(solar_system_id)
           LEFT JOIN corporations AS corporation USING(corporation_id)
           LEFT JOIN alliances AS alliance ON alliance.alliance_id=corporation.alliance_id
           WHERE score.corporation_id=ANY(%s) AND score.ruleset_id=%s
             AND system.residency_inference_allowed
             AND (score.config_version=%s OR score.feature_breakdown->'evidence'->>'algorithm'
               IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14',
                   'corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18','corp-residency-v19','corp-residency-v20','corp-residency-v21'))
             AND score.feature_breakdown->>'disposition'
               IN ('resident_candidate','potential_resident')
             AND (COALESCE((score.feature_breakdown->'evidence'->'observed_activity'->>'active_days')::integer,0) >= 3
               OR score.feature_breakdown->'evidence'->>'algorithm'
                 IN ('corp-residency-v12','corp-residency-v13','corp-residency-v14',
                     'corp-residency-v15','corp-residency-v16','corp-residency-v17','corp-residency-v18','corp-residency-v19','corp-residency-v20','corp-residency-v21'))
           ORDER BY score.score DESC,system.j_name""",
        (corporation_ids, ruleset_id, DEFAULT_RESIDENCY_CONFIG.version),
    )
    return cursor.fetchall()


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
        score_rows = load_corporation_residency_rows(cursor, [corporation_id], ruleset_id)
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
        activity_profile = _load_corporation_activity_profile(
            cursor, corporation_id=corporation_id, observed_at=observed_at,
        )
        recent_activity, recent_activity_total = _load_corporation_recent_activity(
            cursor, corporation_id=corporation_id, observed_at=observed_at,
        )
        structure_losses = _load_structure_losses(
            cursor, owner_corporation_id=corporation_id,
            ruleset_id=ruleset_id, cutoff=cutoff,
        )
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
        timeline_system_ids = sorted(timeline_entries)
        activity_by_system: dict[int, list[date]] = {}
        structure_loss_days: dict[int, list[date]] = {}
        if timeline_system_ids:
            cursor.execute(
                """SELECT activity.solar_system_id,
                      array_agg(activity.day ORDER BY activity.day)
               FROM (
                 SELECT solar_system_id,day FROM corp_system_daily
                 WHERE corporation_id=%s AND solar_system_id=ANY(%s)
                   AND day >= %s AND day <= %s
                 UNION
                 SELECT killmail.solar_system_id,
                        (killmail.occurred_at AT TIME ZONE 'UTC')::date
                 FROM killmail_participants AS participant
                 JOIN killmails AS killmail
                   ON (killmail.killmail_id,killmail.occurred_at)=
                      (participant.killmail_id,participant.occurred_at)
                 WHERE participant.occurred_at >= %s::date
                   AND participant.occurred_at <= %s
                   AND killmail.solar_system_id=ANY(%s)
                   AND COALESCE(participant.event_corporation_id,
                                participant.corporation_id)=%s
               ) AS activity
               GROUP BY activity.solar_system_id""",
                (corporation_id, timeline_system_ids, cutoff, observed_at.date(),
                 cutoff, observed_at, timeline_system_ids, corporation_id),
            )
            activity_by_system = {row[0]: row[1] for row in cursor.fetchall()}
            cursor.execute(
                """SELECT loss.solar_system_id,
                      array_agg(DISTINCT (loss.occurred_at AT TIME ZONE 'UTC')::date)
               FROM structure_loss_events AS loss
               WHERE loss.owner_corporation_id=%s
                 AND loss.solar_system_id=ANY(%s)
                 AND loss.occurred_at >= %s::date AND loss.occurred_at <= %s
                 AND loss.structure_tier IN ('high_residency','medium_utility')
               GROUP BY loss.solar_system_id""",
                (corporation_id, timeline_system_ids, cutoff, observed_at),
            )
            structure_loss_days = {row[0]: sorted(row[1]) for row in cursor.fetchall()}
        timeline_systems = [{
            "solar_system_id": system_id, "j_name": j_name,
            "system_url": f"/?system={j_name}", "status": status,
            "active_days": activity_by_system.get(system_id, []),
            "structure_loss_days": structure_loss_days.get(system_id, []),
            "owned_structure_loss_days": structure_loss_days.get(system_id, []),
        } for system_id, (j_name, status, _rank) in sorted(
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
        "recent_activity": recent_activity,
        "activity_profile": activity_profile,
        "recent_activity_total": recent_activity_total,
        "recent_activity_as_of": observed_at.isoformat().replace("+00:00", "Z"),
        "observed_facts": {"public_structure_loss_count": len(structure_losses),
                           "structure_losses": structure_losses},
        "current_resident_systems": current,
        "potential_resident_systems": potential,
        "past_resident_systems": past,
        "possible_past_resident_systems": possible,
        "history": history,
        "limitations": ["Public killmails are incomplete; absence needs reconciled archive coverage."],
    }
