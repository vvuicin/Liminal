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
from app.history.ruleset_pointer import resolve_ruleset_id
from app.residency.materialize import refresh_corporation_residency_scores
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG, ResidencyScoringConfig
from app.residency.character_episodes import DEFAULT_CHARACTER_EPISODE_CONFIG


@dataclass(frozen=True)
class HistoryMaterializationResult:
    as_of: date
    written_observations: int
    frozen: bool = False


def materialize_history_as_of(
    connection: Connection,
    *,
    as_of: date,
    corporation_config: ResidencyScoringConfig | None = None,
    character_config: CharacterHistoryConfig = DEFAULT_CHARACTER_HISTORY_CONFIG,
    ruleset_id: str | None = None,
    commit: bool = True, lock_source: bool = True,
    character_episode_config=DEFAULT_CHARACTER_EPISODE_CONFIG,
) -> HistoryMaterializationResult:
    """Write one idempotent public observation per qualifying entity/system."""
    ruleset_id = resolve_ruleset_id(connection, ruleset_id)
    from app.residency.episode_store import lock_projection
    lock_projection(connection, ruleset_id, lock_source=lock_source)
    from app.residency.episode_store import uses_episode_model
    from app.residency.episodes import DEFAULT_EPISODE_CONFIG
    episode_model = corporation_config is None and uses_episode_model(connection, ruleset_id)
    refreshed = refresh_corporation_residency_scores(
        connection, as_of=as_of, config=corporation_config, ruleset_id=ruleset_id,
        commit=False, lock_source=lock_source,
    )
    corporation_config = corporation_config or DEFAULT_RESIDENCY_CONFIG
    if refreshed.frozen or (episode_model and refreshed.config_version != DEFAULT_EPISODE_CONFIG.version):
        if commit:
            connection.commit()
        return HistoryMaterializationResult(as_of, 0, frozen=True)
    if episode_model:
        from app.residency.character_store import refresh_character_projection
        written=refresh_character_projection(connection,as_of=as_of,ruleset_id=ruleset_id,
                                             config=character_episode_config,_corporate_projection_current=True)
        if commit:
            connection.commit()
        return HistoryMaterializationResult(as_of,written)
    score_version = refreshed.config_version
    first_day = as_of.fromordinal(as_of.toordinal() - corporation_config.window_days + 1)
    observed_at = datetime.combine(as_of, time.min, UTC)
    written = 0
    with connection.cursor() as cursor:
        coverage = _everef_coverage(cursor, first_day, as_of)
        cursor.execute(
            """SELECT corporation_id,solar_system_id,score,confidence
                 FROM corp_residency_scores
                 WHERE config_version=%s AND ruleset_id=%s
                   AND feature_breakdown->>'disposition'='resident_candidate'""",
            (score_version, ruleset_id),
        )
        corporation_scores = cursor.fetchall()
        corporation_evidence: dict[int, dict[int, float]] = defaultdict(dict)
        for corporation_id, system_id, score, confidence in corporation_scores:
            corporation_evidence[corporation_id][system_id] = float(score)
            if episode_model:
                continue  # The episode projection already persisted corporation history.
            _upsert_observation(
                cursor, "corporation", corporation_id, system_id, observed_at,
                first_day, as_of, float(score), 0.0, float(score), float(confidence),
                "resident", coverage.get(system_id, 0),
                {"relationship": "corporation_direct"}, corporation_config.version,
                ruleset_id,
            )
            _ensure_current_history(cursor, "corporation", corporation_id, system_id, observed_at, float(confidence), corporation_config.version, ruleset_id)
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
                    score.evidence, character_config.version, ruleset_id,
                )
                _ensure_current_history(cursor, "character", character_id, system_id, observed_at, score.confidence, character_config.version, ruleset_id)
                written += 1
        _close_inactive_history(cursor, as_of, ruleset_id=ruleset_id, characters_only=episode_model)
    if commit:
        connection.commit()
    return HistoryMaterializationResult(as_of, written)


def _everef_coverage(cursor: Any, first_day: date, as_of: date) -> dict[int, int]:
    cursor.execute(
        """SELECT solar_system_id,count(*) FROM data_coverage_daily
           WHERE day BETWEEN %s AND %s AND (everef_imported OR zkill_reconciled)
           GROUP BY solar_system_id""",
        (first_day, as_of),
    )
    return dict(cursor.fetchall())


def _upsert_observation(cursor: Any, entity_type: str, entity_id: int, system_id: int,
                        observed_at: datetime, first_day: date, as_of: date,
                        direct_score: float, corporation_score: float, score: float,
                        confidence: float, disposition: str, covered_days: int,
                        evidence: dict[str, object], config_version: str,
                        ruleset_id: str) -> None:
    cursor.execute(
        """INSERT INTO residency_observations
           (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
            direct_score,corporation_score,score,confidence,disposition,everef_covered_days,
            coverage_ratio,evidence,config_version,ruleset_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)
           ON CONFLICT (entity_type,entity_id,solar_system_id,observed_at,config_version,ruleset_id)
           DO UPDATE SET direct_score=EXCLUDED.direct_score,corporation_score=EXCLUDED.corporation_score,
             score=EXCLUDED.score,confidence=EXCLUDED.confidence,disposition=EXCLUDED.disposition,
             everef_covered_days=EXCLUDED.everef_covered_days,coverage_ratio=EXCLUDED.coverage_ratio,
             evidence=EXCLUDED.evidence""",
        (entity_type, entity_id, system_id, observed_at, first_day, as_of, direct_score,
         corporation_score, score, confidence, disposition, covered_days,
         min(1.0, covered_days / 90), json.dumps(evidence), config_version, ruleset_id),
    )


def _ensure_current_history(cursor: Any, entity_type: str, entity_id: int, system_id: int,
                            observed_at: datetime, confidence: float, config_version: str,
                            ruleset_id: str) -> None:
    cursor.execute(
        """UPDATE residency_history SET last_observed_at=%s,last_evaluated_covered_day=%s,confidence=%s
           WHERE entity_type=%s AND entity_id=%s AND solar_system_id=%s
             AND config_version=%s AND ruleset_id=%s
             AND status='current_resident' AND valid_to IS NULL""",
        (observed_at, observed_at.date(), confidence, entity_type, entity_id, system_id, config_version, ruleset_id),
    )
    if cursor.rowcount:
        return
    cursor.execute(
        """INSERT INTO residency_history
           (entity_type,entity_id,solar_system_id,valid_from,status,confidence,summary_evidence,
            config_version,first_observed_at,last_observed_at,last_evaluated_covered_day,ruleset_id)
           VALUES (%s,%s,%s,%s,'current_resident',%s,'{}'::jsonb,%s,%s,%s,%s,%s)""",
        (entity_type, entity_id, system_id, observed_at, confidence, config_version, observed_at, observed_at, observed_at.date(), ruleset_id),
    )


def _close_inactive_history(cursor: Any, as_of: date, *, ruleset_id: str = "legacy", characters_only: bool = False) -> None:
    """Close only established episodes with 21 completed EVE Ref archive days.

    Archive completion is global coverage evidence. R2Z2 rows are deliberately
    ignored here: they can create a positive observation, never a quiet day.
    """
    cursor.execute(
        """SELECT history_id,entity_type,entity_id,solar_system_id,last_observed_at
           FROM residency_history WHERE status='current_resident' AND valid_to IS NULL
             AND last_observed_at IS NOT NULL AND ruleset_id=%s
             AND (NOT %s OR entity_type='character')""",
        (ruleset_id, characters_only),
    )
    for history_id, entity_type, entity_id, system_id, last_observed_at in cursor.fetchall():
        cursor.execute(
            """SELECT count(*) FROM archive_import_runs
               WHERE status='completed' AND day > %s AND day <= %s""",
            (last_observed_at.date(), as_of),
        )
        covered_days = cursor.fetchone()[0]
        if covered_days < 21:
            continue
        status = "likely_moved_out"
        reason = "no_activity_after_covered_window"
        cursor.execute(
            """UPDATE residency_history SET status=%s,valid_to=last_observed_at,
                 departure_reason=%s,departure_evidence=%s::jsonb,
                 last_evaluated_covered_day=%s WHERE history_id=%s""",
            (status, reason, json.dumps({"everef_covered_inactive_days": covered_days}), as_of, history_id),
        )
