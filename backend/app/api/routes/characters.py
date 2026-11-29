"""Public character identity and direct J-space observations."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from threading import Lock
from typing import Any
from urllib.error import URLError

from fastapi import APIRouter, HTTPException, Query, Response

from app.activity.time_windows import infer_activity_window
from app.api.routes.systems import connect_database
from app.esi.client import EsiCircuitOpen, EsiClient, EsiResponseError
from app.history.window import public_history_cutoff
from app.identity.profiles import load_public_profile
from app.identity.zkill_stats import load_zkill_character_profile

router = APIRouter()
esi_client = EsiClient()
SEARCH_LIMIT = 20
RECENT_ACTIVITY_LIMIT = 24
ACTIVITY_PROFILE_DAYS = 90
MIN_SHARED_FRIEND_KILLMAILS = 10
_IDENTITY_TTL = timedelta(minutes=10)
_identity_cache: dict[tuple[int, bool], tuple[datetime, Any]] = {}
_identity_lock = Lock()


def _literal(query: str) -> str:
    return query.casefold().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/characters/suggest")
def suggest_characters(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    """Search indexed local character names without an ESI call while typing."""
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Enter at least two characters")
    prefix = f"{_literal(query)}%"
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT character_id,name FROM characters
               WHERE name IS NOT NULL AND lower(name) LIKE %s
               ORDER BY CASE WHEN lower(name)=%s THEN 0 ELSE 1 END,
                        lower(name),character_id LIMIT %s""",
            (prefix, query.casefold(), SEARCH_LIMIT + 1),
        )
        rows = cursor.fetchall()
    return {"matches": [{"character_id": row[0], "name": row[1]} for row in rows[:SEARCH_LIMIT]],
            "has_more": len(rows) > SEARCH_LIMIT}


@router.get("/characters/search")
def search_characters(q: str = Query(min_length=2, max_length=80)) -> dict[str, Any]:
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(status_code=422, detail="Enter at least two characters")
    if query.isascii() and query.isdecimal():
        character_id = int(query)
        with connect_database() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT name FROM characters WHERE character_id=%s", (character_id,))
            row = cursor.fetchone()
        if row:
            return {"matches": [{"character_id": character_id, "name": row[0]}],
                    "lookup_status": "local"}
        try:
            resolved = esi_client.resolve_names([character_id])
        except EsiResponseError as error:
            if error.status == 404:
                return {"matches": [], "lookup_status": "not_found"}
            return {"matches": [], "lookup_status": "unavailable"}
        except (EsiCircuitOpen, URLError, TimeoutError, OSError, TypeError):
            return {"matches": [], "lookup_status": "unavailable"}
        matches = [{"character_id": item["id"], "name": item.get("name")}
                   for item in resolved if isinstance(item, dict)
                   and item.get("category") == "character" and item.get("id") == character_id]
        return {"matches": matches, "lookup_status": "exact_public" if matches else "not_found"}
    literal = _literal(query)
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT character_id,name FROM characters WHERE name IS NOT NULL
                 AND lower(name) LIKE %s
               ORDER BY CASE WHEN lower(name)=%s THEN 0 ELSE 1 END,
                        lower(name),character_id LIMIT %s""",
            (f"%{literal}%", query.casefold(), SEARCH_LIMIT),
        )
        rows = cursor.fetchall()
    matches = [{"character_id": row[0], "name": row[1]} for row in rows]
    if any(row["name"].casefold() == query.casefold() for row in matches):
        return {"matches": matches, "lookup_status": "local"}
    try:
        resolved = esi_client.resolve_ids([query])
    except (EsiCircuitOpen, EsiResponseError, URLError, TimeoutError, OSError, TypeError):
        return {"matches": matches, "lookup_status": "unavailable"}
    exact = [{"character_id": item["id"], "name": item["name"]}
             for item in resolved.get("characters", [])
             if isinstance(item, dict) and isinstance(item.get("id"), int)
             and isinstance(item.get("name"), str)
             and item["name"].casefold() == query.casefold()]
    seen = {item["character_id"] for item in exact}
    return {"matches": (exact + [item for item in matches if item["character_id"] not in seen])[:SEARCH_LIMIT],
            "lookup_status": "exact_public" if exact else "local" if matches else "not_found"}


def clip_employment_history(records: Any, cutoff: date) -> list[dict[str, Any]]:
    """Clip authoritative ESI start dates; the next record starts the prior interval's end."""
    if not isinstance(records, list):
        return []
    valid: list[tuple[datetime, int, int, bool]] = []
    for item in records:
        if not isinstance(item, dict) or not isinstance(item.get("corporation_id"), int):
            continue
        try:
            started = datetime.fromisoformat(item["start_date"].replace("Z", "+00:00"))
            if started.tzinfo is None:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        valid.append((started.astimezone(UTC), item["corporation_id"],
                      item.get("record_id", 0), item.get("is_deleted") is True))
    valid.sort(key=lambda row: (row[0], row[2]))
    boundary = datetime.combine(cutoff, time.min, UTC)
    output = []
    for index, (started, corporation_id, _record_id, deleted) in enumerate(valid):
        ended = valid[index + 1][0] if index + 1 < len(valid) else None
        if ended and ended <= boundary:
            continue
        if started > datetime.now(UTC):
            continue
        if corporation_id < 2_000_000:
            continue
        output.append({"corporation_id": corporation_id,
                       "valid_from": max(started, boundary).isoformat().replace("+00:00", "Z"),
                       "valid_to": ended.isoformat().replace("+00:00", "Z") if ended else None,
                       "source": "CCP ESI corporation history", "window_limited": started < boundary,
                       "is_deleted": deleted})
    return output[::-1]


def _cached_esi(character_id: int, *, history: bool) -> tuple[Any | None, str]:
    key = (character_id, history)
    now = datetime.now(UTC)
    with _identity_lock:
        cached = _identity_cache.get(key)
        if cached and now - cached[0] < _IDENTITY_TTL:
            return cached[1], "fresh"
    try:
        payload = esi_client.get_public_character(character_id, history=history).payload
        if not isinstance(payload, list if history else dict):
            raise ValueError("Malformed ESI character payload")
    except EsiResponseError as error:
        if error.status == 404:
            raise HTTPException(status_code=404, detail="Character not found") from error
        return (cached[1], "stale") if cached else (None, "unavailable")
    except (EsiCircuitOpen, URLError, TimeoutError, OSError, TypeError, ValueError):
        return (cached[1], "stale") if cached else (None, "unavailable")
    with _identity_lock:
        _identity_cache[key] = (now, payload)
    return payload, "fresh"


def cached_character_corporations(character_ids: list[int], now: datetime) -> dict[int, int]:
    """Find fresh public affiliations without contacting ESI."""
    affiliations = {}
    with _identity_lock:
        for character_id in character_ids:
            cached = _identity_cache.get((character_id, False))
            if cached and now - cached[0] < _IDENTITY_TTL:
                corporation_id = cached[1].get("corporation_id")
                if type(corporation_id) is int and corporation_id > 0:
                    affiliations[character_id] = corporation_id
    return affiliations


@router.get("/characters/{character_id}/profile")
def character_profile(character_id: int) -> dict[str, Any]:
    if character_id <= 0:
        raise HTTPException(status_code=422, detail="Character ID must be positive")
    data, status = _cached_esi(character_id, history=False)
    if data is None:
        return {"character_id": character_id, "name": None, "birthday": None,
                "corporation_id": None, "corporation_name": None,
                "alliance_id": None, "alliance_name": None, "is_ceo": False,
                "status": status, "source": "CCP ESI"}
    if not isinstance(data.get("name"), str) or not isinstance(data.get("corporation_id"), int):
        raise HTTPException(status_code=503, detail="Invalid public character profile")
    corporation_id = data["corporation_id"]
    alliance_id = data.get("alliance_id") if isinstance(data.get("alliance_id"), int) else None
    corporation_profile_data = None
    if corporation_id >= 2_000_000:
        with connect_database() as connection:
            try:
                corporation_profile_data = load_public_profile(connection, corporation_id, esi_client)
            except EsiResponseError:
                pass
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT name FROM corporations WHERE corporation_id=%s", (corporation_id,))
        corporation_row = cursor.fetchone()
        if alliance_id:
            cursor.execute("SELECT name FROM alliances WHERE alliance_id=%s", (alliance_id,))
            alliance_row = cursor.fetchone()
        else:
            alliance_row = None
    return {"character_id": character_id, "name": data["name"],
            "birthday": data.get("birthday"), "corporation_id": corporation_id,
            "corporation_name": corporation_profile_data.get("name") if corporation_profile_data else corporation_row[0] if corporation_row else None,
            "alliance_id": alliance_id, "alliance_name": alliance_row[0] if alliance_row else None,
            "is_ceo": bool(status == "fresh" and corporation_profile_data
                           and corporation_profile_data.get("status") == "fresh"
                           and corporation_profile_data.get("ceo_id") == character_id),
            "status": status, "source": "CCP ESI"}


@router.get("/characters/{character_id}/employment-history")
def character_employment_history(character_id: int) -> dict[str, Any]:
    if character_id <= 0:
        raise HTTPException(status_code=422, detail="Character ID must be positive")
    data, status = _cached_esi(character_id, history=True)
    with connect_database() as connection, connection.cursor() as cursor:
        cutoff = public_history_cutoff(connection)
        entries = clip_employment_history(data, cutoff)
        ids = [entry["corporation_id"] for entry in entries]
        names = {}
        if ids:
            cursor.execute("SELECT corporation_id,name FROM corporations WHERE corporation_id=ANY(%s)", (ids,))
            names = dict(cursor.fetchall())
    return {"character_id": character_id, "status": status,
            "history_cutoff": cutoff, "source": "CCP ESI corporation history",
            "entries": [{**entry, "corporation_name": names.get(entry["corporation_id"])} for entry in entries]}


@router.get("/characters/{character_id}/combat-profile")
def character_combat_profile(character_id: int, response: Response) -> dict[str, Any]:
    stats = load_zkill_character_profile(character_id) if character_id > 0 else None
    response.headers["Cache-Control"] = "public, max-age=600" if stats else "public, max-age=60"
    return {"character_id": character_id, "status": "available" if stats else "unavailable",
            "source": "zKillboard", **({"snuggly_ratio": 100 - stats["danger_ratio"], **stats} if stats else {})}


def _load_character_friends(cursor: Any, character_id: int, observed_at: datetime) -> list[dict[str, Any]]:
    start = observed_at - timedelta(days=ACTIVITY_PROFILE_DAYS)
    cursor.execute(
        """WITH own AS (
             SELECT DISTINCT killmail_id,occurred_at
             FROM killmail_participants
             WHERE character_id=%s AND role IN ('attacker','final_blow')
               AND occurred_at BETWEEN %s AND %s
           ), shared AS (
             SELECT DISTINCT other.killmail_id,other.occurred_at,
                    other.character_id AS friend_id
             FROM own JOIN killmail_participants AS other
               ON (own.killmail_id,own.occurred_at)=(other.killmail_id,other.occurred_at)
             WHERE other.role IN ('attacker','final_blow')
               AND other.occurred_at BETWEEN %s AND %s
               AND other.character_id IS NOT NULL AND other.character_id<>%s
           )
           SELECT shared.friend_id,character.name,count(*) AS shared_killmail_count,
                  max(shared.occurred_at) AS last_shared_at
           FROM shared LEFT JOIN characters AS character
             ON character.character_id=shared.friend_id
           GROUP BY shared.friend_id,character.name HAVING count(*) >= %s
           ORDER BY shared_killmail_count DESC,last_shared_at DESC,shared.friend_id LIMIT 10""",
        (character_id, start, observed_at, start, observed_at, character_id,
         MIN_SHARED_FRIEND_KILLMAILS),
    )
    return [{"character_id": row[0], "name": row[1], "shared_killmail_count": row[2],
             "last_shared_at": row[3]} for row in cursor.fetchall()]


def _load_character_activity_profile(cursor: Any, character_id: int, observed_at: datetime) -> dict[str, Any]:
    start = observed_at - timedelta(days=ACTIVITY_PROFILE_DAYS)
    cursor.execute(
        """SELECT array_agg(event.hour_utc),max(event.occurred_at)
           FROM (SELECT DISTINCT killmail_id,occurred_at,
                 EXTRACT(HOUR FROM occurred_at AT TIME ZONE 'UTC')::integer AS hour_utc
                 FROM killmail_participants WHERE character_id=%s AND occurred_at<=%s) AS event""",
        (character_id, observed_at),
    )
    hours, last_at = cursor.fetchone()
    window = infer_activity_window(hours or [])
    cursor.execute(
        """SELECT participant.ship_type_id,ship.type_name,
                  count(DISTINCT (participant.killmail_id,participant.occurred_at)),
                  count(DISTINCT (participant.occurred_at AT TIME ZONE 'UTC')::date),
                  max(participant.occurred_at)
           FROM killmail_participants AS participant
           JOIN eve_type_classifications AS ship ON ship.type_id=participant.ship_type_id
           WHERE participant.character_id=%s AND participant.occurred_at BETWEEN %s AND %s
             AND ship.category_id=6 AND NOT ship.is_pod
           GROUP BY participant.ship_type_id,ship.type_name
           ORDER BY 3 DESC,4 DESC,5 DESC,participant.ship_type_id LIMIT 10""",
        (character_id, start, observed_at),
    )
    ships = [{"ship_type_id": row[0], "name": row[1], "killmail_count": row[2],
              "active_days": row[3], "last_active_at": row[4]} for row in cursor.fetchall()]
    cursor.execute("SELECT max(day) FROM character_system_daily WHERE character_id=%s AND encounters>0",
                   (character_id,))
    daily_day = cursor.fetchone()[0]
    last_day = max(filter(None, (last_at.date() if last_at else None, daily_day)), default=None)
    return {"lookback_days": ACTIVITY_PROFILE_DAYS,
            "activity_window": ({"timezone": window.timezone,
                                 "start_hour_utc": window.start_hour_utc,
                                 "end_hour_utc": window.end_hour_utc,
                                 "observed_events": window.observed_events} if window else None),
            "last_active_at": last_at if last_at and last_at.date() == last_day else None,
            "last_active_day": last_day, "top_ships": ships,
            "friends": _load_character_friends(cursor, character_id, observed_at)}


def _load_character_recent_activity(
    cursor: Any, character_id: int, observed_at: datetime,
) -> tuple[list[dict[str, Any]], int]:
    cursor.execute(
        """WITH recent AS (
             SELECT killmail.killmail_id,killmail.occurred_at,killmail.solar_system_id,
                    count(*) OVER () AS total_count
             FROM killmails AS killmail
             WHERE killmail.occurred_at BETWEEN %s AND %s
               AND EXISTS (SELECT 1 FROM killmail_participants AS participant
                 WHERE (participant.killmail_id,participant.occurred_at)=
                       (killmail.killmail_id,killmail.occurred_at)
                   AND participant.character_id=%s)
             ORDER BY killmail.occurred_at DESC,killmail.killmail_id DESC LIMIT %s
           )
           SELECT recent.killmail_id,recent.occurred_at,system.j_name,recent.total_count,
                  victim_character.name,victim_corporation.name,victim_ship.type_name,
                  victim.ship_type_id,final_blow_character.name,
                  final_blow_corporation.name,final_blow_ship.type_name,
                  COALESCE(killmail.total_value_isk,
                    NULLIF(killmail.raw_json->'zkb'->>'totalValue','')::numeric,
                    NULLIF(killmail.raw_json->>'totalValue','')::numeric),
                  victim.character_id=%s,
                  COALESCE(victim.event_corporation_id,victim.corporation_id),
                  COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
           FROM recent JOIN killmails AS killmail
             ON (killmail.killmail_id,killmail.occurred_at)=(recent.killmail_id,recent.occurred_at)
           JOIN wormhole_systems AS system ON system.solar_system_id=recent.solar_system_id
           LEFT JOIN killmail_participants AS victim
             ON (victim.killmail_id,victim.occurred_at)=(recent.killmail_id,recent.occurred_at)
             AND victim.role='victim'
           LEFT JOIN characters AS victim_character ON victim_character.character_id=victim.character_id
           LEFT JOIN corporations AS victim_corporation ON victim_corporation.corporation_id=
             COALESCE(victim.event_corporation_id,victim.corporation_id)
           LEFT JOIN eve_type_classifications AS victim_ship ON victim_ship.type_id=victim.ship_type_id
           LEFT JOIN LATERAL (SELECT participant.* FROM killmail_participants AS participant
             WHERE (participant.killmail_id,participant.occurred_at)=
                   (recent.killmail_id,recent.occurred_at) AND participant.role='final_blow'
             ORDER BY participant.participant_index LIMIT 1) AS final_blow ON TRUE
           LEFT JOIN characters AS final_blow_character ON final_blow_character.character_id=final_blow.character_id
           LEFT JOIN corporations AS final_blow_corporation ON final_blow_corporation.corporation_id=
             COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
           LEFT JOIN eve_type_classifications AS final_blow_ship ON final_blow_ship.type_id=final_blow.ship_type_id
           ORDER BY recent.occurred_at DESC,recent.killmail_id DESC""",
        (observed_at - timedelta(hours=24), observed_at, character_id,
         RECENT_ACTIVITY_LIMIT, character_id),
    )
    rows = cursor.fetchall()
    return ([{"killmail_id": row[0], "occurred_at": row[1], "system_name": row[2],
              "victim_name": row[4], "victim_corporation_name": row[5],
              "victim_corporation_id": row[13],
              "ship_name": row[6], "ship_type_id": row[7],
              "final_blow_name": row[8], "final_blow_corporation_name": row[9],
              "final_blow_corporation_id": row[14],
              "final_blow_ship_name": row[10], "total_value": row[11],
              "is_loss": row[12]} for row in rows], rows[0][3] if rows else 0)


@router.get("/characters/{character_id}/recent-activity")
def character_recent_activity(character_id: int, response: Response) -> dict[str, Any]:
    if character_id <= 0:
        raise HTTPException(status_code=422, detail="Character ID must be positive")
    observed_at = datetime.now(UTC)
    with connect_database() as connection, connection.cursor() as cursor:
        activity, total = _load_character_recent_activity(cursor, character_id, observed_at)
    response.headers["Cache-Control"] = "no-store"
    return {"recent_activity": activity, "recent_activity_total": total,
            "recent_activity_as_of": observed_at.isoformat().replace("+00:00", "Z")}


@router.get("/characters/{character_id}")
def character_report(character_id: int, response: Response) -> dict[str, Any]:
    """Read dated personal episodes and current classification from the active projection."""
    if character_id <= 0:
        raise HTTPException(status_code=422, detail="Character ID must be positive")
    observed_at = datetime.now(UTC)
    response.headers["Cache-Control"] = "no-store"
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cutoff = public_history_cutoff(connection)
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        active = cursor.fetchone()
        ruleset_id = active[0] if active else None
        cursor.execute("SELECT name FROM characters WHERE character_id=%s", (character_id,))
        identity = cursor.fetchone()
        cursor.execute(
            """SELECT history.solar_system_id,system.j_name,
                      GREATEST(history.valid_from,%s::date::timestamptz),history.valid_to,
                      GREATEST(history.first_observed_at,%s::date::timestamptz),
                      history.last_observed_at,history.status,history.confidence,
                      history.summary_evidence,history.departure_reason,
                      history.departure_evidence,history.config_version
               FROM residency_history AS history
               JOIN wormhole_systems AS system USING(solar_system_id)
               WHERE history.entity_type='character' AND history.entity_id=%s
                 AND history.ruleset_id=%s
                 AND (history.valid_to IS NULL OR history.valid_to >= %s::date)
                 AND (history.config_version IN ('character-residency-v2','character-residency-v3') OR (
                 EXISTS (SELECT 1 FROM character_system_daily AS daily
                   WHERE daily.character_id=history.entity_id
                     AND daily.solar_system_id=history.solar_system_id
                     AND daily.day >= %s AND daily.encounters>0)
                 AND EXISTS (SELECT 1 FROM residency_observations AS observation
                   WHERE observation.entity_type='character'
                     AND observation.entity_id=history.entity_id
                     AND observation.solar_system_id=history.solar_system_id
                     AND observation.ruleset_id=history.ruleset_id
                     AND observation.config_version=history.config_version
                     AND observation.observed_at >= history.valid_from
                     AND (history.valid_to IS NULL OR observation.observed_at <= history.valid_to)
                     AND observation.window_end >= %s
                     AND observation.direct_score >= 60)))
               ORDER BY history.valid_from DESC,history.history_id""",
            (cutoff, cutoff, character_id, ruleset_id, cutoff, cutoff, cutoff),
        )
        episodes = [{"solar_system_id": row[0], "j_name": row[1],
                     "system_url": f"/?system={row[1]}", "valid_from": row[2],
                     "valid_to": row[3], "first_observed_at": row[4],
                     "last_observed_at": row[5], "status": row[6],
                     "confidence": row[7], "evidence": row[8] or {},
                     "departure_reason": row[9], "departure_evidence": row[10],
                     "config_version": row[11]} for row in cursor.fetchall()]
        latest: dict[int, dict[str, Any]] = {}
        for episode in episodes:
            latest.setdefault(episode["solar_system_id"], episode)
        current = [episode for episode in latest.values()
                   if episode["status"] == "current_resident" and episode["valid_to"] is None]
        potential=[]
        from app.history.ruleset import target_ruleset_id
        cursor.execute("""SELECT score.solar_system_id,system.j_name,score.rationale,score.config_version
          FROM character_home_scores score JOIN wormhole_systems system USING(solar_system_id)
          WHERE score.ruleset_id=%s AND score.character_id=%s
            AND score.config_version IN ('character-residency-v2','character-residency-v3') ORDER BY system.j_name""",(ruleset_id,character_id))
        character_scores=cursor.fetchall()
        episode_version=character_scores[0][3] if character_scores else None
        if episode_version is None:
            # A character with no scores still belongs to the published ruleset,
            # whose version must stay stable while a new binary replays.
            cursor.execute("""SELECT config_version FROM (
                SELECT config_version FROM character_home_scores WHERE ruleset_id=%s
                  AND config_version IN ('character-residency-v2','character-residency-v3')
                UNION
                SELECT config_version FROM residency_history WHERE ruleset_id=%s AND entity_type='character'
                  AND config_version IN ('character-residency-v2','character-residency-v3')
                ) published ORDER BY config_version DESC LIMIT 1""",(ruleset_id,ruleset_id))
            published=cursor.fetchone()
            episode_version=published[0] if published else None
        episode_model=episode_version is not None or ruleset_id==target_ruleset_id(connection)
        episode_version=episode_version or "character-residency-v3"
        if episode_model:
            current=[]
            for sid,j_name,rationale,version in character_scores:
                state=rationale['status']
                if state not in {'resident','potential_resident'}:
                    continue
                entry={'solar_system_id':sid,'j_name':j_name,'system_url':f'/?system={j_name}',
                    'valid_from':rationale.get('first_supported'),'valid_to':None,
                    'last_observed_at':rationale.get('last_supported') or rationale.get('last_activity'),
                    'status':'current_resident' if state=='resident' else state,
                    'confidence':rationale['confidence'],'evidence':rationale['evidence'],'config_version':version}
                (current if state=='resident' else potential).append(entry)
        current_ids={e['solar_system_id'] for e in (*current,*potential)}
        past = [episode for episode in latest.values()
                if episode["status"] == "likely_moved_out" and episode['solar_system_id'] not in current_ids]
        profile = _load_character_activity_profile(cursor, character_id, observed_at)
        recent, recent_total = _load_character_recent_activity(cursor, character_id, observed_at)
        system_ids = sorted(set(latest)|current_ids)
        activity: dict[int, list[date]] = {}
        if system_ids:
            cursor.execute(
                """SELECT activity.solar_system_id,array_agg(activity.day ORDER BY activity.day)
                   FROM (SELECT solar_system_id,day FROM character_system_daily
                         WHERE character_id=%s AND solar_system_id=ANY(%s)
                           AND day BETWEEN %s AND %s
                         UNION
                         SELECT killmail.solar_system_id,
                                (killmail.occurred_at AT TIME ZONE 'UTC')::date
                         FROM killmail_participants AS participant
                         JOIN killmails AS killmail
                           ON (killmail.killmail_id,killmail.occurred_at)=
                              (participant.killmail_id,participant.occurred_at)
                         WHERE participant.character_id=%s
                           AND participant.occurred_at BETWEEN %s::date AND %s
                           AND killmail.solar_system_id=ANY(%s)) AS activity
                   GROUP BY activity.solar_system_id""",
                (character_id, system_ids, cutoff, observed_at.date(),
                 character_id, cutoff, observed_at, system_ids),
            )
            activity = {row[0]: row[1] for row in cursor.fetchall()}
        timeline_systems = [{"solar_system_id": episode["solar_system_id"],
                             "j_name": episode["j_name"], "system_url": episode["system_url"],
                             "status": episode["status"],
                             "active_days": activity.get(episode["solar_system_id"], []),
                             "structure_loss_days": []}
                            for episode in (*current, *potential, *past)]
        cursor.execute("SELECT min(day) FROM archive_import_runs WHERE status='completed'")
        archive_start = cursor.fetchone()[0]
        timeline_start = cutoff if archive_start else min(
            (day for days in activity.values() for day in days), default=observed_at.date())
    return {"ruleset_id": ruleset_id, "character_id": character_id,
            "character_name": identity[0] if identity else None,
            "history_cutoff": cutoff, "residency_rule": episode_version if episode_model else "character-history-v1",
            "current_resident_systems": current, "past_resident_systems": past,
            "potential_resident_systems":potential,
            "history": episodes, "activity_profile": profile,
            "activity_timeline": {"start_day": timeline_start,
                                  "end_day": observed_at.date(), "systems": timeline_systems},
            "recent_activity": recent, "recent_activity_total": recent_total,
            "recent_activity_as_of": observed_at.isoformat().replace("+00:00", "Z"),
            "limitations": ["Character residency uses personal participation; corporation homes and structure ownership are never assigned to a pilot.",
                            "Public killmail gaps and quiet days limit residency conclusions."]}
