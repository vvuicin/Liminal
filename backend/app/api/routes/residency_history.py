"""Read-only durable public residency history reports."""
from __future__ import annotations

from typing import Any, Literal

import psycopg2
from fastapi import APIRouter, HTTPException, Query

from app.api.routes.systems import connect_database

router = APIRouter()


def _history(entity_type: Literal["corporation", "character"], entity_id: int, limit: int) -> dict[str, Any]:
    if entity_type == "corporation" and entity_id < 2_000_000:
        raise HTTPException(status_code=422, detail="NPC corporations have no residency history")
    with connect_database() as connection, connection.cursor() as cursor:
        cursor.execute(
            """SELECT history.solar_system_id,system.j_name,history.valid_from,history.valid_to,
                      history.first_observed_at,history.last_observed_at,history.status,
                      history.confidence,history.summary_evidence,history.departure_reason,
                      history.departure_evidence,history.last_evaluated_covered_day,history.config_version
                 FROM residency_history AS history
                 JOIN wormhole_systems AS system USING(solar_system_id)
                 WHERE history.entity_type=%s AND history.entity_id=%s
                   AND history.ruleset_id=(SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true)
                 ORDER BY history.valid_from DESC LIMIT %s""",
            (entity_type, entity_id, limit),
        )
        episodes = [
            {"solar_system_id": row[0], "j_name": row[1], "valid_from": row[2], "valid_to": row[3],
             "first_observed_at": row[4], "last_observed_at": row[5], "status": row[6],
             "confidence": row[7], "evidence": row[8], "departure_reason": row[9],
             "departure_evidence": row[10], "last_evaluated_covered_day": row[11], "config_version": row[12]}
            for row in cursor.fetchall()
        ]
    return {"entity_type": entity_type, "entity_id": entity_id, "episodes": episodes,
            "limitations": ["Public killmail observations are incomplete; absence labels require EVE Ref archive coverage."]}


@router.get("/corporations/{corporation_id}/residency-history")
def corporation_history(corporation_id: int, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    return _history("corporation", corporation_id, limit)


@router.get("/characters/{character_id}/residency-history")
def character_history(character_id: int, limit: int = Query(default=100, ge=1, le=500)) -> dict[str, Any]:
    return _history("character", character_id, limit)
