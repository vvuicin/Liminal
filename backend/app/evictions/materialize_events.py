"""Group qualifying losses and append coverage-aware eviction assessments."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from psycopg2.extensions import connection as Connection

from app.evictions.assessment import (
    DEFAULT_EVICTION_CONFIG,
    ActivityWindow,
    EvictionAssessmentConfig,
    EvictionStatus,
    assess_eviction,
)
from app.history.ruleset_pointer import resolve_ruleset_id


@dataclass(frozen=True)
class EvictionMaterializationResult:
    grouped_losses: int
    assessed_events: int
    likely_evicted_events: int


def refresh_eviction_events(
    connection: Connection,
    *,
    as_of: datetime | None = None,
    config: EvictionAssessmentConfig = DEFAULT_EVICTION_CONFIG,
    ruleset_id: str | None = None,
    commit: bool = True,
) -> EvictionMaterializationResult:
    """Idempotently group eligible public losses, then append one assessment."""
    as_of = as_of or datetime.now(UTC)
    ruleset_id = resolve_ruleset_id(connection, ruleset_id)
    from app.residency.episode_store import uses_episode_model
    if uses_episode_model(connection, ruleset_id):
        return EvictionMaterializationResult(0, 0, 0)
    grouped = _group_eligible_losses(connection, config, as_of, ruleset_id, commit)
    assessed = 0
    likely = 0
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT event_id,affected_corporation_id,solar_system_id,first_loss_at,last_loss_at
                 FROM eviction_events
                 WHERE first_loss_at <= %s AND ruleset_id=%s
                 ORDER BY first_loss_at,event_id""",
            (as_of, ruleset_id),
        )
        events = cursor.fetchall()
        for event_id, corp_id, system_id, first_loss_at, last_loss_at in events:
            pre = _activity_window(
                cursor, corp_id, system_id,
                first_loss_at.date() - timedelta(days=config.pre_loss_days),
                first_loss_at.date(),
            )
            post_start = last_loss_at.date() + timedelta(days=1)
            post_end = max(
                post_start,
                min(as_of.date(), post_start + timedelta(days=config.post_loss_observation_days)),
            )
            post = _activity_window(cursor, corp_id, system_id, post_start, post_end)
            assessment = assess_eviction(
                first_loss_at=last_loss_at, as_of=as_of,
                affected_corporation_id=corp_id, pre_loss=pre, post_loss=post, config=config,
            )
            cursor.execute(
                """UPDATE eviction_events SET status=%s,confidence=%s,rationale=%s::jsonb,
                       last_assessed_at=%s,pre_loss_metrics=%s::jsonb,post_loss_metrics=%s::jsonb
                   WHERE event_id=%s""",
                (
                    assessment.status.value, assessment.confidence,
                    json.dumps(assessment.rationale), as_of,
                    json.dumps(pre.evidence()), json.dumps(post.evidence()), event_id,
                ),
            )
            cursor.execute(
                """INSERT INTO eviction_assessments
                   (event_id,assessed_at,window_start,window_end,metrics,conclusion,config_version,ruleset_id)
                   VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s,%s)""",
                (
                    event_id, as_of, first_loss_at - timedelta(days=config.pre_loss_days),
                    post_end, json.dumps(assessment.rationale), assessment.status.value, config.version,
                    ruleset_id,
                ),
            )
            if assessment.status is EvictionStatus.LIKELY_EVICTED:
                cursor.execute(
                    """UPDATE residency_history
                       SET status='likely_evicted',
                           departure_reason='eligible_structure_loss_and_inactivity',
                           departure_evidence=%s::jsonb
                       WHERE entity_type='corporation' AND entity_id=%s
                         AND solar_system_id=%s AND status='likely_moved_out'
                         AND ruleset_id=%s
                         AND valid_from <= %s AND valid_to >= %s""",
                    (
                        json.dumps({"post_loss": post.evidence(), "eviction_event_id": str(event_id)}),
                        corp_id, system_id, ruleset_id, first_loss_at, first_loss_at,
                    ),
                )
                likely += 1
            assessed += 1
    if commit:
        connection.commit()
    return EvictionMaterializationResult(grouped, assessed, likely)


def _group_eligible_losses(connection: Connection, config: EvictionAssessmentConfig,
                           as_of: datetime, ruleset_id: str, commit: bool) -> int:
    grouped = 0
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT loss.killmail_id,loss.occurred_at,loss.solar_system_id,
                      correlation.affected_corporation_id,loss.owner_corporation_id
                 FROM structure_loss_events AS loss
                 JOIN structure_loss_correlations AS correlation USING(killmail_id)
                 LEFT JOIN eviction_event_structure_losses AS linked
                   ON linked.killmail_id=loss.killmail_id AND linked.ruleset_id=%s
                 WHERE correlation.eligible_for_assessment AND linked.killmail_id IS NULL
                   AND correlation.ruleset_id=%s
                   AND loss.structure_tier IN ('high_residency','medium_utility')
                   AND loss.occurred_at <= %s
                 ORDER BY loss.occurred_at,loss.killmail_id""",
            (ruleset_id, ruleset_id, as_of),
        )
        for killmail_id, occurred_at, system_id, corp_id, owner_corp_id in cursor.fetchall():
            cursor.execute(
                """SELECT event_id FROM eviction_events
                   WHERE affected_corporation_id=%s AND solar_system_id=%s
                     AND ruleset_id=%s
                     AND last_loss_at >= %s
                   ORDER BY last_loss_at DESC,event_id DESC LIMIT 1""",
                (corp_id, system_id, ruleset_id, occurred_at - timedelta(days=14)),
            )
            row = cursor.fetchone()
            if row:
                event_id = row[0]
                cursor.execute(
                    """UPDATE eviction_events SET last_loss_at=GREATEST(last_loss_at,%s),
                           structure_owner_corp_ids=(SELECT ARRAY(
                             SELECT DISTINCT value FROM unnest(structure_owner_corp_ids || ARRAY[%s]::bigint[]) value
                             WHERE value IS NOT NULL ORDER BY value))
                       WHERE event_id=%s""",
                    (occurred_at, owner_corp_id, event_id),
                )
            else:
                cursor.execute(
                    """INSERT INTO eviction_events
                       (affected_corporation_id,structure_owner_corp_ids,solar_system_id,
                        first_loss_at,last_loss_at,status,confidence,rationale,ruleset_id)
                       VALUES (%s,CASE WHEN %s IS NULL THEN '{}'::bigint[] ELSE ARRAY[%s]::bigint[] END,
                               %s,%s,%s,'structure_lost',.2,'{}'::jsonb,%s)
                       RETURNING event_id""",
                    (corp_id, owner_corp_id, owner_corp_id, system_id, occurred_at, occurred_at, ruleset_id),
                )
                event_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO eviction_event_structure_losses(event_id,killmail_id,ruleset_id) VALUES (%s,%s,%s)",
                (event_id, killmail_id, ruleset_id),
            )
            grouped += 1
    if commit:
        connection.commit()
    return grouped


def _activity_window(
    cursor: object,
    corporation_id: int,
    system_id: int,
    start: object,
    end: object,
) -> ActivityWindow:
    cursor.execute(
        """WITH coverage AS (
                 SELECT day FROM data_coverage_daily
                 WHERE solar_system_id=%s AND day >= %s AND day < %s
                   AND (everef_imported OR zkill_reconciled)
               ), activity AS (
                 SELECT day,active_pilot_ids,encounters,losses FROM corp_system_daily
                 WHERE corporation_id=%s AND solar_system_id=%s AND day >= %s AND day < %s
               )
               SELECT (SELECT count(*) FROM coverage),
                      (SELECT count(*) FROM activity),
                      (SELECT count(DISTINCT pilot_id) FROM activity,
                        LATERAL unnest(active_pilot_ids) pilot_id),
                      COALESCE((SELECT sum(encounters) FROM activity),0),
                      COALESCE((SELECT sum(losses) FROM activity),0)""",
        (system_id, start, end, corporation_id, system_id, start, end),
    )
    covered, active, pilots, encounters, losses = cursor.fetchone()
    return ActivityWindow((end - start).days, covered, active, pilots, encounters, losses)


