import os
from datetime import date

import psycopg2
import pytest

from app.residency.materialize import refresh_corporation_residency_scores


@pytest.mark.integration
def test_materializer_replaces_one_config_snapshot_without_npc_scores() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009997
    corporation_id = 21009997
    as_of = date(2026, 10, 30)

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J111111',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            "SELECT ensure_liminal_monthly_partitions(%s)", (date(2026, 10, 1),)
        )
        for day in (date(2026, 10, 1), date(2026, 10, 8), date(2026, 10, 15)):
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,1,1,1,ARRAY[21003]::bigint[])""",
                (corporation_id, system_id, day),
            )
            cursor.execute(
                """INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
                   VALUES (%s,%s,true)""",
                (system_id, day),
            )
        connection.commit()
        cursor.execute(
            """INSERT INTO corp_residency_scores
               (corporation_id,solar_system_id,config_version,score,confidence,
                system_concentration_ratio,feature_breakdown,computed_at)
               VALUES (%s,%s,'corp-residency-v1',1,1,0,'{}'::jsonb,now())""",
            (corporation_id, system_id),
        )
        connection.commit()
        first = refresh_corporation_residency_scores(connection, as_of=as_of)
        second = refresh_corporation_residency_scores(connection, as_of=as_of)
        assert first.written_scores == second.written_scores == 1
        cursor.execute(
            """SELECT score,feature_breakdown->>'disposition'
               FROM corp_residency_scores
               WHERE corporation_id=%s AND solar_system_id=%s AND config_version='corp-residency-v11'""",
            (corporation_id, system_id),
        )
        score, disposition = cursor.fetchone()
        assert score > 0
        assert disposition
        cursor.execute(
            "SELECT count(*) FROM corp_residency_scores WHERE config_version='corp-residency-v1'"
        )
        assert cursor.fetchone()[0] == 1
        cursor.execute(
            "SELECT count(*) FROM corp_residency_scores WHERE corporation_id < 2000000"
        )
        assert cursor.fetchone()[0] == 0

        cursor.execute(
            "DELETE FROM corp_residency_scores WHERE config_version IN ('corp-residency-v1','corp-residency-v11')"
        )
        cursor.execute(
            "DELETE FROM corp_system_daily WHERE solar_system_id=%s", (system_id,)
        )
        cursor.execute(
            "DELETE FROM data_coverage_daily WHERE solar_system_id=%s", (system_id,)
        )
        cursor.execute(
            "DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,)
        )


@pytest.mark.integration
def test_materializer_hides_a_confirmed_evicted_corporation_from_current_residency() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009994
    corporation_id = 21009994
    as_of = date(2026, 10, 30)
    activity_days = (
        date(2026, 8, 20), date(2026, 8, 27), date(2026, 9, 3),
        date(2026, 9, 10), date(2026, 9, 17), date(2026, 9, 24),
        date(2026, 10, 1), date(2026, 10, 22),
    )
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J111114',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        for month in (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)):
            cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (month,))
        for day in activity_days:
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,1,1,ARRAY[21004,21005,21006]::bigint[])""",
                (corporation_id, system_id, day),
            )
        cursor.execute(
            """INSERT INTO eviction_events
               (affected_corporation_id,structure_owner_corp_ids,solar_system_id,
                first_loss_at,last_loss_at,status,confidence,rationale)
               VALUES (%s,'{}'::bigint[],%s,'2026-10-01T00:00:00Z',
                       '2026-10-01T00:00:00Z','likely_evicted',.8,'{}'::jsonb)""",
            (corporation_id, system_id),
        )
        connection.commit()
        refresh_corporation_residency_scores(connection, as_of=as_of)
        cursor.execute(
            """SELECT score,feature_breakdown->>'disposition',
                      feature_breakdown->'evidence'->'eviction_assessment'->>'suppresses_current_residency'
               FROM corp_residency_scores
               WHERE corporation_id=%s AND solar_system_id=%s AND config_version='corp-residency-v11'""",
            (corporation_id, system_id),
        )
        score, disposition, suppressed = cursor.fetchone()
        assert score == 79
        assert disposition == "visitor"
        assert suppressed == "true"
        cursor.execute("DELETE FROM corp_residency_scores WHERE config_version='corp-residency-v11'")
        cursor.execute("DELETE FROM eviction_events WHERE affected_corporation_id=%s", (corporation_id,))
        cursor.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
