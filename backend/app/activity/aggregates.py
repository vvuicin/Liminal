"""Rerunnable corporation and character daily activity aggregation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from psycopg2.extensions import connection as Connection

from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID, record_source_change


@dataclass(frozen=True)
class AggregationResult:
    day: date
    character_rows: int
    corporation_rows: int
    structure_losses: int
    coverage_rows: int


def adjacent_structure_days(connection: Connection, day: date, *, cutoff: date) -> set[date]:
    """Structure losses near a UTC boundary depend on combat on both dates."""
    start = datetime.combine(day, time.min, UTC)
    end = start + timedelta(days=1)
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT DISTINCT (occurred_at AT TIME ZONE 'UTC')::date
            FROM structure_loss_events
            WHERE occurred_at >= %s
              AND (occurred_at >= %s AND occurred_at < %s
                   OR occurred_at BETWEEN %s AND %s)
        """, (datetime.combine(cutoff, time.min, UTC),
              start - timedelta(hours=6), start, end, end + timedelta(hours=6)))
        return {row[0] for row in cursor.fetchall()}


def aggregate_day(connection: Connection, day: date, *, commit: bool = True) -> AggregationResult:
    next_day = day + timedelta(days=1)
    with connection.cursor() as cursor:
        # Match source writers and live refresh: take the handoff lock before
        # daily row locks, and keep source revisions stable until commit.
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
        cursor.execute("DELETE FROM character_system_daily WHERE day=%s", (day,))
        cursor.execute("DELETE FROM corp_system_daily WHERE day=%s", (day,))
        cursor.execute(
            """WITH activity AS (
                 SELECT p.*,k.solar_system_id,k.killmail_id AS event_id,k.occurred_at AS event_at,
                        COALESCE(p.event_corporation_id,p.corporation_id) AS event_corp,
                        COALESCE(p.event_alliance_id,p.alliance_id) AS event_alliance,
                        COALESCE(t.is_home_utility_signal,p.is_home_utility_signal) AS utility,
                        COALESCE(t.is_pod,false) AS pod,
                        COALESCE(t.is_ratting_ship,false) AS ratting
                 FROM killmail_participants p
                 JOIN killmails k USING(killmail_id,occurred_at)
                 LEFT JOIN eve_type_classifications t ON t.type_id=p.ship_type_id
                 WHERE k.occurred_at >= %s AND k.occurred_at < %s
                   AND p.character_id IS NOT NULL
               ), rolled AS (
                 SELECT character_id,solar_system_id,%s::date AS day,
                        (array_agg(event_corp ORDER BY event_at DESC)
                          FILTER (WHERE event_corp IS NOT NULL))[1] AS corporation_id,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role IN ('attacker','final_blow')) AS kills,
                        count(DISTINCT (event_id,event_at)) FILTER (WHERE role='victim') AS losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND utility) AS utility_losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND pod) AS pod_losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND ratting) AS ratting_losses,
                        count(DISTINCT (event_id,event_at)) AS encounters
                 FROM activity GROUP BY character_id,solar_system_id
               )
               INSERT INTO character_system_daily
                 (character_id,corporation_id,solar_system_id,day,kills,losses,
                  utility_losses,pod_losses,ratting_losses,encounters)
               SELECT character_id,corporation_id,solar_system_id,day,kills,losses,
                      utility_losses,pod_losses,ratting_losses,encounters FROM rolled""",
            (day, next_day, day),
        )
        character_rows = cursor.rowcount
        cursor.execute(
            """WITH activity AS (
                 SELECT p.*,k.solar_system_id,k.killmail_id AS event_id,k.occurred_at AS event_at,
                        COALESCE(p.event_corporation_id,p.corporation_id) AS event_corp,
                        COALESCE(p.event_alliance_id,p.alliance_id) AS event_alliance,
                        COALESCE(t.is_home_utility_signal,p.is_home_utility_signal) AS utility,
                        COALESCE(t.is_pod,false) AS pod,
                        COALESCE(t.is_ratting_ship,false) AS ratting,
                        t.structure_tier
                 FROM killmail_participants p
                 JOIN killmails k USING(killmail_id,occurred_at)
                 LEFT JOIN eve_type_classifications t ON t.type_id=p.ship_type_id
                 WHERE k.occurred_at >= %s AND k.occurred_at < %s
                   AND COALESCE(p.event_corporation_id,p.corporation_id) >= 2000000
               ), rolled AS (
                 SELECT event_corp AS corporation_id,solar_system_id,%s::date AS day,
                        (array_agg(event_alliance ORDER BY event_at DESC)
                          FILTER (WHERE event_alliance IS NOT NULL))[1] AS alliance_id,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role IN ('attacker','final_blow')) AS kills,
                        count(DISTINCT (event_id,event_at)) FILTER (WHERE role='victim') AS losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND utility) AS utility_losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND pod) AS pod_losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND ratting) AS ratting_losses,
                        count(DISTINCT (event_id,event_at)) FILTER
                          (WHERE role='victim' AND structure_tier IS NOT NULL) AS structure_losses,
                        count(DISTINCT (event_id,event_at)) AS encounters,
                        COALESCE(array_agg(DISTINCT character_id ORDER BY character_id)
                          FILTER (WHERE character_id IS NOT NULL),'{}'::bigint[]) AS active_pilot_ids
                 FROM activity GROUP BY event_corp,solar_system_id
               )
               INSERT INTO corp_system_daily
                 (corporation_id,alliance_id,solar_system_id,day,kills,losses,
                  utility_losses,pod_losses,ratting_losses,structure_losses,
                  encounters,active_pilot_ids)
               SELECT corporation_id,alliance_id,solar_system_id,day,kills,losses,
                      utility_losses,pod_losses,ratting_losses,structure_losses,
                      encounters,active_pilot_ids FROM rolled""",
            (day, next_day, day),
        )
        corporation_rows = cursor.rowcount
        # A type-classification correction can turn a previously classified
        # structure victim into a non-structure.  Reconciliation must remove
        # the now-stale distilled fact before it is upserted again.  Current reports use the corrected source evidence.
        cursor.execute(
            """DELETE FROM structure_loss_events AS loss
               WHERE loss.occurred_at >= %s AND loss.occurred_at < %s
                 AND NOT EXISTS (
                   SELECT 1
                   FROM killmail_participants AS participant
                   JOIN eve_type_classifications AS type_classification
                     ON type_classification.type_id = participant.ship_type_id
                   WHERE participant.killmail_id = loss.killmail_id
                     AND participant.occurred_at = loss.occurred_at
                     AND participant.role = 'victim'
                     AND type_classification.structure_tier IS NOT NULL
                 )""",
            (day, next_day),
        )
        cursor.execute(
            """WITH attacker AS (
                 SELECT p.killmail_id,p.occurred_at,
                        array_agg(DISTINCT COALESCE(p.event_corporation_id,p.corporation_id))
                          FILTER (WHERE COALESCE(p.event_corporation_id,p.corporation_id)>=2000000)
                          AS corporation_ids,
                        array_agg(DISTINCT COALESCE(p.event_alliance_id,p.alliance_id))
                          FILTER (WHERE COALESCE(p.event_alliance_id,p.alliance_id) IS NOT NULL)
                          AS alliance_ids
                 FROM killmail_participants p
                 WHERE p.occurred_at >= %s AND p.occurred_at < %s AND p.role<>'victim'
                 GROUP BY p.killmail_id,p.occurred_at
               ), victim AS (
                 SELECT k.killmail_id,k.occurred_at,k.solar_system_id,
                        COALESCE(p.event_corporation_id,p.corporation_id) AS owner_corp,
                        COALESCE(p.event_alliance_id,p.alliance_id) AS owner_alliance,
                        p.ship_type_id,t.structure_tier,a.corporation_ids,a.alliance_ids
                 FROM killmails k JOIN killmail_participants p
                   USING(killmail_id,occurred_at)
                 JOIN eve_type_classifications t ON t.type_id=p.ship_type_id
                 LEFT JOIN attacker a USING(killmail_id,occurred_at)
                 WHERE k.occurred_at >= %s AND k.occurred_at < %s
                   AND p.role='victim' AND t.structure_tier IS NOT NULL
               ), structure_facts AS (
                 SELECT v.*,
                        COALESCE(array_agg(DISTINCT
                          COALESCE(defender.event_corporation_id,defender.corporation_id)
                          ORDER BY COALESCE(defender.event_corporation_id,defender.corporation_id))
                          FILTER (
                            WHERE COALESCE(defender.event_corporation_id,defender.corporation_id) >= 2000000
                              AND COALESCE(defender.event_corporation_id,defender.corporation_id)
                                  IS DISTINCT FROM v.owner_corp
                          ),'{}'::bigint[]) AS co_defender_corp_ids
                 FROM victim v
                 LEFT JOIN killmails defender_killmail
                   ON defender_killmail.solar_system_id = v.solar_system_id
                  AND defender_killmail.occurred_at BETWEEN v.occurred_at - INTERVAL '6 hours'
                                                      AND v.occurred_at + INTERVAL '6 hours'
                  AND (defender_killmail.killmail_id,defender_killmail.occurred_at)
                      <> (v.killmail_id,v.occurred_at)
                 LEFT JOIN killmail_participants defender
                   ON defender.killmail_id = defender_killmail.killmail_id
                  AND defender.occurred_at = defender_killmail.occurred_at
                  AND defender.role = 'victim'
                  AND v.corporation_ids IS NOT NULL
                  AND EXISTS (
                     SELECT 1
                     FROM killmail_participants defender_attacker
                     WHERE defender_attacker.killmail_id = defender_killmail.killmail_id
                       AND defender_attacker.occurred_at = defender_killmail.occurred_at
                       AND defender_attacker.role <> 'victim'
                       AND COALESCE(
                         defender_attacker.event_corporation_id,
                         defender_attacker.corporation_id
                       ) = ANY(v.corporation_ids)
                   )
                 GROUP BY v.killmail_id,v.occurred_at,v.solar_system_id,v.owner_corp,
                          v.owner_alliance,v.ship_type_id,v.structure_tier,
                          v.corporation_ids,v.alliance_ids
               )
               INSERT INTO structure_loss_events
                 (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                  owner_alliance_id,structure_type_id,structure_tier,co_defender_corp_ids,
                  attacker_summary)
               SELECT fact.killmail_id,fact.occurred_at,fact.solar_system_id,fact.owner_corp,
                      fact.owner_alliance,fact.ship_type_id,fact.structure_tier,
                      fact.co_defender_corp_ids,
                      jsonb_build_object(
                        'corporation_ids',COALESCE(fact.corporation_ids,'{}'::bigint[]),
                        'alliance_ids',COALESCE(fact.alliance_ids,'{}'::bigint[]))
               FROM structure_facts fact
               ON CONFLICT(killmail_id) DO UPDATE SET
                 occurred_at=EXCLUDED.occurred_at,
                 solar_system_id=EXCLUDED.solar_system_id,
                 owner_corporation_id=EXCLUDED.owner_corporation_id,
                 owner_alliance_id=EXCLUDED.owner_alliance_id,
                 structure_type_id=EXCLUDED.structure_type_id,
                 structure_tier=EXCLUDED.structure_tier,
                 co_defender_corp_ids=EXCLUDED.co_defender_corp_ids,
                 attacker_summary=EXCLUDED.attacker_summary""",
            (day, next_day, day, next_day),
        )
        structure_losses = cursor.rowcount
        cursor.execute(
            """INSERT INTO data_coverage_daily
                 (solar_system_id,day,everef_imported,r2z2_count)
               SELECT solar_system_id,%s::date,
                      EXISTS(SELECT 1 FROM archive_import_runs
                        WHERE day=%s AND status='completed' AND coverage_source='everef'),
                      count(*) FILTER (WHERE source_name='r2z2')
               FROM killmails WHERE occurred_at >= %s AND occurred_at < %s
               GROUP BY solar_system_id
               ON CONFLICT(solar_system_id,day) DO UPDATE SET
                 everef_imported=data_coverage_daily.everef_imported
                   OR EXCLUDED.everef_imported,
                 r2z2_count=GREATEST(data_coverage_daily.r2z2_count,EXCLUDED.r2z2_count)""",
            (day, day, day, next_day),
        )
        coverage_rows = cursor.rowcount
    # A manual aggregate rebuild changes replay inputs even when combat rows
    # and archive completion do not change.
    record_source_change(connection, day, "daily_aggregates")
    if commit:
        connection.commit()
    return AggregationResult(
        day,
        character_rows,
        corporation_rows,
        structure_losses,
        coverage_rows,
    )
