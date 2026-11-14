from datetime import date, timedelta
import os

import psycopg2
import pytest

from app.history.materialize import materialize_history_as_of


@pytest.mark.integration
def test_materializer_writes_separate_corporation_and_character_observations_idempotently() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    as_of = date(2026, 11, 13)
    system_a, system_b = 31009990, 31009991
    corporation_id, character_id = 21009990, 91009990
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,
                has_npc_stations,residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J990A',11000001,true,false,true,'test','test','test'),
                      (%s,'J990B',11000001,true,false,true,'test','test','test')
               ON CONFLICT (solar_system_id) DO NOTHING""",
            (system_a, system_b),
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (date(2026, 11, 1),))
        for offset in (0, 7, 14, 21, 28, 35):
            day = as_of - timedelta(days=offset)
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,kills,losses,active_pilot_ids)
                   VALUES (%s,%s,%s,1,0,ARRAY[%s]::bigint[])
                   ON CONFLICT DO NOTHING""",
                (corporation_id, system_a, day, character_id),
            )
            cursor.execute(
                """INSERT INTO character_system_daily
                   (character_id,corporation_id,solar_system_id,day,kills,losses,encounters)
                   VALUES (%s,%s,%s,%s,1,0,1)
                   ON CONFLICT DO NOTHING""",
                (character_id, corporation_id, system_b, day),
            )
        for offset in range(90):
            day = as_of - timedelta(days=offset)
            for system_id in (system_a, system_b):
                cursor.execute(
                    """INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
                       VALUES (%s,%s,true) ON CONFLICT DO NOTHING""",
                    (system_id, day),
                )
        connection.commit()

        first = materialize_history_as_of(connection, as_of=as_of)
        second = materialize_history_as_of(connection, as_of=as_of)

        assert first.written_observations == 2
        assert second.written_observations == 2
        cursor.execute(
            """SELECT entity_type,entity_id,solar_system_id,everef_covered_days,evidence->>'relationship'
               FROM residency_observations
               WHERE entity_id IN (%s,%s) ORDER BY entity_type""",
            (corporation_id, character_id),
        )
        rows = cursor.fetchall()
        cursor.execute("DELETE FROM residency_observations WHERE entity_id IN (%s,%s)", (corporation_id, character_id))
        cursor.execute("DELETE FROM residency_history WHERE entity_id IN (%s,%s)", (corporation_id, character_id))
        cursor.execute("DELETE FROM character_system_daily WHERE character_id=%s", (character_id,))
        cursor.execute("DELETE FROM corp_system_daily WHERE corporation_id=%s", (corporation_id,))
        cursor.execute("DELETE FROM data_coverage_daily WHERE solar_system_id IN (%s,%s)", (system_a, system_b))
        cursor.execute("DELETE FROM corp_residency_scores WHERE corporation_id=%s", (corporation_id,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id IN (%s,%s)", (system_a, system_b))
    assert rows == [
        ("character", character_id, system_b, 90, "direct_evidence_conflicts_with_corporation_home"),
        ("corporation", corporation_id, system_a, 90, "corporation_direct"),
    ]
