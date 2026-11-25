"""Recent public J-space combat grouped by system for the Live page."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg2
from fastapi import APIRouter, Response
from psycopg2.extras import RealDictCursor

from app.core.config import settings

router = APIRouter()
WINDOW_MINUTES = 60
MINIMUM_KILLMAILS = 10


def connect_database() -> psycopg2.extensions.connection:
    return psycopg2.connect(settings.database_url, connect_timeout=2)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


@router.get("/live-activity")
def live_activity(response: Response) -> dict[str, Any]:
    """Return systems with ten or more distinct kills in the previous hour."""
    observed_at = _utc_now()
    window_start = observed_at - timedelta(minutes=WINDOW_MINUTES)
    with connect_database() as connection, connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """WITH recent AS MATERIALIZED (
                 SELECT DISTINCT ON (killmail_id)
                        killmail_id,occurred_at,solar_system_id
                 FROM killmails
                 WHERE occurred_at >= %s AND occurred_at <= %s
                 ORDER BY killmail_id,occurred_at DESC
               ), qualifying AS (
                 SELECT solar_system_id,count(*) AS killmail_count,
                        max(occurred_at) AS latest_kill_at
                 FROM recent
                 GROUP BY solar_system_id HAVING count(*) >= %s
               )
               SELECT qualifying.solar_system_id,system.j_name,
                      qualifying.killmail_count,qualifying.latest_kill_at,
                      recent.killmail_id,recent.occurred_at,
                      victim_character.name AS victim_name,
                      COALESCE(victim.event_corporation_id,victim.corporation_id)
                        AS victim_corporation_id,
                      victim_corporation.name AS victim_corporation_name,
                      victim_ship.type_name AS ship_name,
                      victim.ship_type_id AS ship_type_id,
                      final_blow_character.name AS final_blow_name,
                      COALESCE(final_blow.event_corporation_id,final_blow.corporation_id)
                        AS final_blow_corporation_id,
                      final_blow_corporation.name AS final_blow_corporation_name,
                      final_blow_ship.type_name AS final_blow_ship_name,
                      COALESCE(killmail.total_value_isk,
                        NULLIF(killmail.raw_json->'zkb'->>'totalValue','')::numeric,
                        NULLIF(killmail.raw_json->>'totalValue','')::numeric)
                        AS total_value
               FROM qualifying
               JOIN wormhole_systems AS system USING(solar_system_id)
               JOIN recent USING(solar_system_id)
               JOIN killmails AS killmail USING(killmail_id,occurred_at)
               LEFT JOIN LATERAL (
                 SELECT participant.* FROM killmail_participants AS participant
                 WHERE (participant.killmail_id,participant.occurred_at)=
                       (recent.killmail_id,recent.occurred_at)
                   AND participant.role='victim'
                 ORDER BY participant.participant_index LIMIT 1
               ) AS victim ON TRUE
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
               ORDER BY qualifying.latest_kill_at DESC,qualifying.solar_system_id,
                        recent.occurred_at DESC,recent.killmail_id DESC""",
            (window_start, observed_at, MINIMUM_KILLMAILS),
        )
        rows = cursor.fetchall()
    systems: list[dict[str, Any]] = []
    for row in rows:
        if not systems or systems[-1]["solar_system_id"] != row["solar_system_id"]:
            systems.append({
                "solar_system_id": row["solar_system_id"],
                "j_name": row["j_name"],
                "killmail_count": row["killmail_count"],
                "latest_kill_at": _iso(row["latest_kill_at"]),
                "killmails": [],
            })
        systems[-1]["killmails"].append({
            "killmail_id": row["killmail_id"],
            "occurred_at": _iso(row["occurred_at"]),
            "victim_name": row["victim_name"],
            "victim_corporation_id": row["victim_corporation_id"],
            "victim_corporation_name": row["victim_corporation_name"],
            "ship_name": row["ship_name"],
            "ship_type_id": row["ship_type_id"],
            "final_blow_name": row["final_blow_name"],
            "final_blow_corporation_id": row["final_blow_corporation_id"],
            "final_blow_corporation_name": row["final_blow_corporation_name"],
            "final_blow_ship_name": row["final_blow_ship_name"],
            "total_value": float(row["total_value"]) if row["total_value"] is not None else None,
        })
    response.headers["Cache-Control"] = "no-store"
    return {
        "as_of": _iso(observed_at),
        "window_minutes": WINDOW_MINUTES,
        "minimum_killmails": MINIMUM_KILLMAILS,
        "systems": systems,
    }
