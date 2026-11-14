import os
from datetime import UTC, datetime

import psycopg2
import pytest


@pytest.mark.integration
def test_jspace_fk_and_old_partition_drop_preserve_permanent_summaries() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    at = datetime(2020, 1, 15, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        with pytest.raises(psycopg2.errors.ForeignKeyViolation):
            cursor.execute(
                """INSERT INTO killmails
                (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,payload_hash,normalized_version)
                VALUES (900001,now(),30000142,'x','test','x','test')"""
            )
        connection.rollback()
        cursor.execute(
            """INSERT INTO wormhole_systems
            (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
             residency_inference_allowed,source_name,source_version,source_url)
            VALUES (31000005,'Thera',11000001,false,true,true,'test','test','test')
            ON CONFLICT(solar_system_id) DO NOTHING"""
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2020-01-01')")
        cursor.execute(
            """INSERT INTO killmails
            (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,payload_hash,normalized_version)
            VALUES (900001,%s,31000005,'x','test','x','test')""",
            (at,),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
            (killmail_id,occurred_at,solar_system_id,structure_type_id,structure_tier)
            VALUES (900001,%s,31000005,35832,'high_residency')""",
            (at,),
        )
        cursor.execute("DROP TABLE killmail_participants_2020_01")
        cursor.execute("DROP TABLE killmails_2020_01")
        cursor.execute("SELECT count(*) FROM structure_loss_events WHERE killmail_id=900001")
        assert cursor.fetchone()[0] == 1
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=900001")
