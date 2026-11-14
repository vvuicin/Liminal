import os
from datetime import date, timedelta

import psycopg2
import pytest

from app.cli.verify_residency import load_system_verification
from app.residency.scoring import ResidencyDisposition, ResidencyScoringConfig


@pytest.mark.integration
def test_cli_loads_aggregate_facts_without_writing_scores() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31000005
    corporation_id = 21009999
    start = date(2026, 10, 1)
    as_of = date(2026, 10, 30)
    config = ResidencyScoringConfig(window_days=30, version="cli-test-v1")

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'Thera',11000001,false,true,true,'test','test','test')
               ON CONFLICT(solar_system_id) DO NOTHING""",
            (system_id,),
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (start,))
        for offset in range(30):
            cursor.execute(
                """INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
                   VALUES (%s,%s,true) ON CONFLICT(solar_system_id,day) DO NOTHING""",
                (system_id, start + timedelta(days=offset)),
            )
        for day in (start + timedelta(days=offset) for offset in (0, 4, 7, 11, 14, 18, 21, 28)):
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,1,1,1,ARRAY[21001]::bigint[])""",
                (corporation_id, system_id, day),
            )
        connection.commit()
        cursor.execute("SELECT count(*) FROM corp_residency_scores")
        score_rows_before = cursor.fetchone()[0]

        report = load_system_verification(
            connection,
            system_name="Thera",
            as_of=as_of,
            corporation_id=corporation_id,
            config=config,
        )

        cursor.execute("SELECT count(*) FROM corp_residency_scores")
        assert cursor.fetchone()[0] == score_rows_before
        assert report.covered_days == 30
        assert report.scores[0].disposition is ResidencyDisposition.RESIDENT_CANDIDATE
        assert report.scores[0].config_version == "cli-test-v1"

        cursor.execute(
            "DELETE FROM corp_system_daily WHERE corporation_id=%s AND day BETWEEN %s AND %s",
            (corporation_id, start, as_of),
        )
        cursor.execute(
            "DELETE FROM data_coverage_daily WHERE solar_system_id=%s AND day BETWEEN %s AND %s",
            (system_id, start, as_of),
        )
