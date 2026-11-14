import os
from datetime import UTC, datetime

import psycopg2
import pytest

from app.maintenance.retention import RetentionConfig, run_retention


@pytest.mark.integration
def test_retention_prunes_payloads_drops_old_partitions_and_preserves_history() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    now = datetime(2026, 11, 30, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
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
            (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
             payload_hash,normalized_version,raw_json)
            VALUES
            (880001,'2020-01-15T00:00:00Z',31000005,'old','test','old','v1','{}'),
            (880002,'2026-11-01T00:00:00Z',31000005,'recent','test','recent','v1','{}')"""
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
            (killmail_id,occurred_at,solar_system_id,structure_type_id,structure_tier)
            VALUES (880001,'2020-01-15T00:00:00Z',31000005,35832,'high_residency')"""
        )
        cursor.execute(
            """INSERT INTO residency_history
            (entity_type,entity_id,solar_system_id,valid_from,status,confidence,
             summary_evidence,config_version)
            VALUES ('corporation',2000001,31000005,'2020-01-01T00:00:00Z',
                    'former_resident',0.8,'{}','test')"""
        )
        cursor.execute(
            """INSERT INTO data_coverage_daily
               (solar_system_id,day,everef_imported,r2z2_count)
               VALUES (31000005,'2020-01-15',true,1)"""
        )
        cursor.execute(
            """INSERT INTO archive_import_runs(day,source_url,status,completed_at)
               VALUES ('2020-01-15','test','completed','2020-01-16T00:00:00Z')"""
        )
        cursor.execute(
            """INSERT INTO maintenance_runs(started_at,completed_at,status)
               VALUES ('2020-01-15T00:00:00Z','2020-01-15T00:01:00Z','completed')"""
        )
        connection.commit()

        result = run_retention(
            connection,
            config=RetentionConfig(
                raw_json_days=14,
                combat_days=90,
                daily_days=180,
                future_months=2,
            ),
            now=now,
        )

        assert "killmails_2020_01" in result.dropped_partitions
        assert "killmail_participants_2020_01" in result.dropped_partitions
        assert "character_system_daily_2020_01" in result.dropped_partitions
        assert "corp_system_daily_2020_01" in result.dropped_partitions
        assert result.raw_json_pruned == 2
        cursor.execute("SELECT raw_json FROM killmails WHERE killmail_id=880002")
        assert cursor.fetchone()[0] is None
        cursor.execute("SELECT count(*) FROM structure_loss_events WHERE killmail_id=880001")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT count(*) FROM residency_history WHERE entity_id=2000001")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT to_regclass('killmails_2027_01')")
        assert cursor.fetchone()[0] == "killmails_2027_01"
        cursor.execute("SELECT count(*) FROM data_coverage_daily WHERE day='2020-01-15'")
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT count(*) FROM archive_import_runs WHERE day='2020-01-15'")
        assert cursor.fetchone()[0] == 0
        cursor.execute(
            "SELECT count(*) FROM maintenance_runs WHERE started_at='2020-01-15T00:00:00Z'"
        )
        assert cursor.fetchone()[0] == 0

        cursor.execute("DELETE FROM killmails WHERE killmail_id=880002")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=880001")
        cursor.execute("DELETE FROM residency_history WHERE entity_id=2000001")
