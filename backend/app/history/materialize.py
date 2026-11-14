"""Persist explainable corporation and character residency observations."""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

from psycopg2.extensions import connection as Connection

from app.history.character_scoring import (
    DEFAULT_CHARACTER_HISTORY_CONFIG,
    CharacterDailyActivity,
    CharacterHistoryConfig,
    score_character_system,
)
from app.residency.materialize import refresh_corporation_residency_scores
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG, ResidencyScoringConfig


@dataclass(frozen=True)
class HistoryMaterializationResult:
    as_of: date
    written_observations: int


def materialize_history_as_of(
    connection: Connection,
    *,
    as_of: date,
    corporation_config: ResidencyScoringConfig = DEFAULT_RESIDENCY_CONFIG,
    character_config: CharacterHistoryConfig = DEFAULT_CHARACTER_HISTORY_CONFIG,
) -> HistoryMaterializationResult:
    """Write one idempotent public observation per qualifying entity/system."""
    refresh_corporation_residency_scores(connection, as_of=as_of, config=corporation_config)
    first_day = as_of.fromordinal(as_of.toordinal() - corporation_config.window_days + 1)
    observed_at = datetime.combine(as_of, time.min, UTC)
    written = 0
    with connection.cursor() as cursor:
        coverage = _everef_coverage(cursor, first_day, as_of)
        cursor.execute(
            """SELECT corporation_id,solar_system_id,score,confidence
                 FROM corp_residency_scores
                 WHERE config_version=%s
                   AND feature_breakdown->>'disposition'='resident_candidate'""",
            (corporation_config.version,),
        )
        corporation_scores = cursor.fetchall()
        corporation_evidence: dict[int, dict[int, float]] = defaultdict(dict)
        for corporation_id, system_id, score, confidence in corporation_scores:
            corporation_evidence[corporation_id][system_id] = float(score)
            _upsert_observation(
                cursor, "corporation", corporation_id, system_id, observed_at,
                first_day, as_of, float(score), 0.0, float(score), float(confidence),
                "resident", coverage.get(system_id, 0),
                {"relationship": "corporation_direct"}, corporation_config.version,
            )
            _ensure_current_history(cursor, "corporation", corporation_id, system_id, observed_at, float(confidence), corporation_config.version)
            written += 1
        cursor.execute(
            """SELECT character_id,corporation_id,solar_system_id,day
                 FROM character_system_daily
                 WHERE day BETWEEN %s AND %s
                 ORDER BY character_id,day""",
            (first_day, as_of),
        )
        activities: dict[int, list[CharacterDailyActivity]] = defaultdict(list)
        systems_by_character: dict[int, set[int]] = defaultdict(set)
        for character_id, corporation_id, system_id, day in cursor:
            activities[character_id].append(CharacterDailyActivity(character_id, corporation_id, system_id, day))
            systems_by_character[character_id].add(system_id)
        for character_id, systems in systems_by_character.items():
            corp_ids = {item.corporation_id for item in activities[character_id] if item.corporation_id is not None}
            evidence = {
                system_id: score
                for corporation_id in corp_ids
                for system_id, score in corporation_evidence.get(corporation_id, {}).items()
            }
            for system_id in systems:
                score = score_character_system(
                    character_id=character_id, solar_system_id=system_id,
                    activities=activities[character_id], corporation_evidence=evidence,
                    covered_days=coverage.get(system_id, 0), as_of=as_of, config=character_config,
                )
                if not score.is_resident:
                    continue
                _upsert_observation(
                    cursor, "character", character_id, system_id, observed_at,
                    first_day, as_of, score.direct_score, score.corporation_score,
                    score.score, score.confidence, "resident", coverage.get(system_id, 0),
                    score.evidence, character_config.version,
                )
                _ensure_current_history(cursor, "character", character_id, system_id, observed_at, score.confidence, character_config.version)
                written += 1
    connection.commit()
    return HistoryMaterializationResult(as_of, written)


def _everef_coverage(cursor: Any, first_day: date, as_of: date) -> dict[int, int]:
    cursor.execute(
        """SELECT solar_system_id,count(*) FROM data_coverage_daily
           WHERE day BETWEEN %s AND %s AND everef_imported
           GROUP BY solar_system_id""",
        (first_day, as_of),
    )
    return dict(cursor.fetchall())


def _upsert_observation(cursor: Any, entity_type: str, entity_id: int, system_id: int,
                        observed_at: datetime, first_day: date, as_of: date,
                        direct_score: float, corporation_score: float, score: float,
                        confidence: float, disposition: str, covered_days: int,
                        evidence: dict[str, object], config_version: str) -> None:
    cursor.execute(
        """INSERT INTO residency_observations
           (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
            direct_score,corporation_score,score,confidence,disposition,everef_covered_days,
            coverage_ratio,evidence,config_version)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
           ON CONFLICT (entity_type,entity_id,solar_system_id,observed_at,config_version)
           DO UPDATE SET direct_score=EXCLUDED.direct_score,corporation_score=EXCLUDED.corporation_score,
             score=EXCLUDED.score,confidence=EXCLUDED.confidence,disposition=EXCLUDED.disposition,
             everef_covered_days=EXCLUDED.everef_covered_days,coverage_ratio=EXCLUDED.coverage_ratio,
             evidence=EXCLUDED.evidence""",
        (entity_type, entity_id, system_id, observed_at, first_day, as_of, direct_score,
         corporation_score, score, confidence, disposition, covered_days,
         min(1.0, covered_days / 90), json.dumps(evidence), config_version),
    )


def _ensure_current_history(cursor: Any, entity_type: str, entity_id: int, system_id: int,
                            observed_at: datetime, confidence: float, config_version: str) -> None:
    cursor.execute(
        """UPDATE residency_history SET last_observed_at=%s,confidence=%s
           WHERE entity_type=%s AND entity_id=%s AND solar_system_id=%s
             AND config_version=%s AND status='current_resident' AND valid_to IS NULL""",
        (observed_at, confidence, entity_type, entity_id, system_id, config_version),
    )
    if cursor.rowcount:
        return
    cursor.execute(
        """INSERT INTO residency_history
           (entity_type,entity_id,solar_system_id,valid_from,status,confidence,summary_evidence,
            config_version,first_observed_at,last_observed_at)
           VALUES (%s,%s,%s,%s,'current_resident',%s,'{}'::jsonb,%s,%s,%s)""",
        (entity_type, entity_id, system_id, observed_at, confidence, config_version, observed_at, observed_at),
    )
