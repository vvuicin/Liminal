"""Batched public activity for IDs held in the browser's Favorites list."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.api.routes.characters import cached_character_corporations
from app.api.routes.corporations import load_corporation_residency_rows
from app.api.routes.systems import connect_database
from app.history.ruleset_pointer import resolve_ruleset_id
from app.history.window import public_history_cutoff

router = APIRouter()
MAX_BATCH_SIZE = 50
EntityId = Annotated[int, Field(strict=True, gt=0, lt=2**63)]
SystemId = Annotated[int, Field(strict=True, gt=0, lt=2**31)]
CorporationId = Annotated[int, Field(strict=True, ge=2_000_000, lt=2**63)]


class FavoriteIds(BaseModel):
    system_ids: list[SystemId] = Field(default_factory=list, max_length=MAX_BATCH_SIZE)
    corporation_ids: list[CorporationId] = Field(default_factory=list, max_length=MAX_BATCH_SIZE)
    pilot_ids: list[EntityId] = Field(default_factory=list, max_length=MAX_BATCH_SIZE)


def _utc_now() -> datetime:
    return datetime.now(UTC)


ACTIVITY_QUERY = """
    WITH recent AS MATERIALIZED (
        SELECT killmail_id, occurred_at, solar_system_id
        FROM killmails
        WHERE occurred_at BETWEEN %(start)s AND %(now)s
    ), participants AS MATERIALIZED (
        SELECT recent.killmail_id, recent.occurred_at, p.character_id,
               COALESCE(p.event_corporation_id, p.corporation_id) AS corporation_id
        FROM recent
        JOIN killmail_participants p USING (killmail_id, occurred_at)
        WHERE p.character_id=ANY(%(pilot_ids)s)
           OR COALESCE(p.event_corporation_id,p.corporation_id)=ANY(%(corporation_ids)s)
    ), matches AS (
        SELECT 'systems' AS kind, solar_system_id AS id, killmail_id, occurred_at
        FROM recent WHERE solar_system_id=ANY(%(system_ids)s)
        UNION ALL
        SELECT 'corporations', corporation_id, killmail_id, occurred_at
        FROM participants WHERE corporation_id=ANY(%(corporation_ids)s)
        UNION ALL
        SELECT 'pilots', character_id, killmail_id, occurred_at
        FROM participants WHERE character_id=ANY(%(pilot_ids)s)
    ), counts AS (
        SELECT kind,id,count(DISTINCT killmail_id) AS killmail_count,max(occurred_at) AS latest_kill_at
        FROM matches GROUP BY kind,id
    ), retained_participants AS MATERIALIZED (
        SELECT p.occurred_at,p.character_id,
               COALESCE(p.event_corporation_id,p.corporation_id) AS corporation_id
        FROM killmail_participants p
        JOIN killmails k USING (killmail_id,occurred_at)
        WHERE p.occurred_at BETWEEN %(cutoff)s AND %(now)s
          AND (p.character_id=ANY(%(pilot_ids)s)
               OR COALESCE(p.event_corporation_id,p.corporation_id)=ANY(%(corporation_ids)s))
    ), latest AS (
        SELECT 'systems' AS kind,solar_system_id AS id,max(occurred_at) AS latest_kill_at
        FROM killmails
        WHERE solar_system_id=ANY(%(system_ids)s) AND occurred_at BETWEEN %(cutoff)s AND %(now)s
        GROUP BY solar_system_id
        UNION ALL
        SELECT 'corporations',corporation_id,max(occurred_at) FROM retained_participants
        WHERE corporation_id=ANY(%(corporation_ids)s) GROUP BY corporation_id
        UNION ALL
        SELECT 'pilots',character_id,max(occurred_at) FROM retained_participants
        WHERE character_id=ANY(%(pilot_ids)s) GROUP BY character_id
    ), daily_activity AS (
        SELECT 'systems' AS kind,solar_system_id AS id,day FROM corp_system_daily
        WHERE solar_system_id=ANY(%(system_ids)s) AND encounters>0
          AND day BETWEEN %(cutoff_day)s AND %(today)s
        UNION ALL
        SELECT 'systems',solar_system_id,day FROM character_system_daily
        WHERE solar_system_id=ANY(%(system_ids)s) AND encounters>0
          AND day BETWEEN %(cutoff_day)s AND %(today)s
        UNION ALL
        SELECT 'corporations',corporation_id,day FROM corp_system_daily
        WHERE corporation_id=ANY(%(corporation_ids)s) AND encounters>0
          AND day BETWEEN %(cutoff_day)s AND %(today)s
        UNION ALL
        SELECT 'pilots',character_id,day FROM character_system_daily
        WHERE character_id=ANY(%(pilot_ids)s) AND encounters>0
          AND day BETWEEN %(cutoff_day)s AND %(today)s
    ), latest_days AS (
        SELECT kind,id,max(day) AS latest_kill_day FROM daily_activity GROUP BY kind,id
    ), identities AS (
        SELECT 'systems' AS kind, requested.id, systems.j_name AS name
        FROM unnest(%(system_ids)s::integer[]) AS requested(id)
        LEFT JOIN wormhole_systems AS systems ON systems.solar_system_id=requested.id
        UNION ALL
        SELECT 'corporations', requested.id, corps.name
        FROM unnest(%(corporation_ids)s::bigint[]) AS requested(id)
        LEFT JOIN corporations AS corps ON corps.corporation_id=requested.id
        UNION ALL
        SELECT 'pilots', requested.id, pilots.name
        FROM unnest(%(pilot_ids)s::bigint[]) AS requested(id)
        LEFT JOIN characters AS pilots ON pilots.character_id=requested.id
    ), losses AS (
        SELECT solar_system_id,count(*) AS total FROM structure_loss_events
        WHERE solar_system_id=ANY(%(system_ids)s) AND occurred_at BETWEEN %(start)s AND %(now)s
          AND structure_tier IN ('high_residency','medium_utility')
        GROUP BY solar_system_id
    )
    SELECT identities.kind,identities.id,identities.name,
           COALESCE(counts.killmail_count,0),latest.latest_kill_at,COALESCE(losses.total,0),
           latest_days.latest_kill_day
    FROM identities
    LEFT JOIN counts USING (kind,id)
    LEFT JOIN latest USING (kind,id)
    LEFT JOIN latest_days USING (kind,id)
    LEFT JOIN losses ON identities.kind='systems' AND losses.solar_system_id=identities.id
    ORDER BY identities.kind,identities.id
"""


@router.post("/favorites/activity")
def favorites_activity(request: FavoriteIds, response: Response) -> dict:
    """Return 24-hour counts and latest retained activity without storing membership."""
    response.headers["Cache-Control"] = "no-store"
    observed_at = _utc_now()
    results = {"systems": [], "corporations": [], "pilots": []}
    ids = {key: list(dict.fromkeys(items)) for key, items in request.model_dump().items()}
    if not any(ids.values()):
        return {"as_of": observed_at, **results}

    affiliations = cached_character_corporations(ids["pilot_ids"], observed_at)
    residences = {}
    corporation_names = {}
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cutoff_day = public_history_cutoff(connection)
        cursor.execute(ACTIVITY_QUERY, {
            **ids, "start": observed_at - timedelta(hours=24), "now": observed_at,
            "cutoff": datetime.combine(cutoff_day, datetime.min.time(), UTC),
            "cutoff_day": cutoff_day, "today": observed_at.date(),
        })
        activity_rows = cursor.fetchall()
        if ids["corporation_ids"]:
            score_rows = load_corporation_residency_rows(cursor, ids["corporation_ids"], resolve_ruleset_id(connection, None))
            for corporation_id, _, _, _, evidence, *_, system_name in score_rows:
                residences.setdefault(corporation_id, []).append(
                    {"name": system_name, "disposition": evidence["disposition"]},
                )
        if affiliations:
            cursor.execute("SELECT corporation_id,name FROM corporations WHERE corporation_id=ANY(%s)",
                           (list(set(affiliations.values())),))
            corporation_names = dict(cursor.fetchall())

    for kind, entity_id, name, count, latest, losses, daily_day in activity_rows:
        exact_day = latest.date() if latest else None
        last_day = max(filter(None, (exact_day, daily_day)), default=None)
        # Daily evidence does not retain an exact event time. Never invent midnight
        # or display an older exact time when a newer daily observation exists.
        if exact_day != last_day:
            latest = None
        summary = {"id": entity_id, "name": name, "killmail_count": count, "latest_kill_at": latest,
                   "latest_kill_day": last_day}
        if kind == "systems":
            summary["structure_losses"] = losses
        elif kind == "corporations":
            summary["residencies"] = residences.get(entity_id, [])
        else:
            corporation_id = affiliations.get(entity_id)
            summary["corporation"] = (
                {"id": corporation_id, "name": corporation_names.get(corporation_id)}
                if corporation_id is not None else None
            )
        results[kind].append(summary)
    return {"as_of": observed_at, **results}
