import os
from datetime import UTC, datetime

import psycopg2
import pytest

from app.maintenance.retention import MaintenanceDeferred, RetentionConfig, run_retention
from app.history.replay import HISTORY_REPLAY_LOCK_ID


@pytest.mark.integration
def test_maintenance_defers_while_historical_replay_is_reading_partitions() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as replay, psycopg2.connect(url) as maintenance:
        with replay.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        replay.commit()
        with maintenance.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM maintenance_runs")
            before = cursor.fetchone()[0]
        with pytest.raises(MaintenanceDeferred):
            run_retention(maintenance)
        with maintenance.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM maintenance_runs")
            assert cursor.fetchone()[0] == before
        with replay.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORY_REPLAY_LOCK_ID,))


@pytest.mark.integration
@pytest.mark.parametrize("tuning_mode", [True, False])
def test_retention_prunes_payloads_and_keeps_replay_evidence_only_while_tuning(tuning_mode: bool) -> None:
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
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2025-11-01')")
        cursor.execute(
            """INSERT INTO killmails
            (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
             payload_hash,normalized_version,raw_json)
            VALUES
            (880001,'2025-11-29T00:00:00Z',31000005,'old','test','old','v1','{}'),
            (880002,'2026-11-01T00:00:00Z',31000005,'recent','test','recent','v1','{}')"""
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
            (killmail_id,occurred_at,solar_system_id,structure_type_id,structure_tier)
            VALUES (880001,'2025-11-29T00:00:00Z',31000005,35832,'high_residency')"""
        )
        cursor.execute(
            """INSERT INTO killmail_participants
               (killmail_id,occurred_at,participant_index,role,character_id,corporation_id)
               VALUES (880001,'2025-11-29T00:00:00Z',0,'victim',2110000001,2000001)"""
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
               VALUES (31000005,'2025-11-29',true,1)"""
        )
        cursor.execute(
            """INSERT INTO archive_import_runs(day,source_url,status,completed_at)
               SELECT day::date,'test','completed',day + interval '1 day'
               FROM generate_series('2025-11-29'::date,'2026-11-29'::date,interval '1 day') day
               WHERE day::date <> '2026-07-13'::date
               ON CONFLICT(day) DO NOTHING"""
        )
        cursor.execute(
            """INSERT INTO maintenance_runs(started_at,completed_at,status)
               VALUES ('2020-01-15T00:00:00Z','2020-01-15T00:01:00Z','completed')"""
        )
        cursor.execute(
            """INSERT INTO historical_residency_runs
               (run_key,lookback_days,requested_start_day,requested_end_day,status,completed_at)
               VALUES ('historical_residency_foundation',365,'2020-01-01','2020-12-31',
                       'completed','2021-01-01T00:00:00Z')"""
        )
        connection.commit()

        result = run_retention(
            connection,
            config=RetentionConfig(
                raw_json_days=14,
                combat_days=90,
                daily_days=180,
                tuning_mode=tuning_mode,
                future_months=2,
            ),
            now=now,
        )

        assert ("killmails_2025_11" not in result.dropped_partitions) == tuning_mode
        assert ("killmail_participants_2025_11" not in result.dropped_partitions) == tuning_mode
        assert "character_system_daily_2025_11" not in result.dropped_partitions
        assert "corp_system_daily_2025_11" not in result.dropped_partitions
        assert "killmails_2020_01" in result.dropped_partitions
        assert result.raw_json_pruned == 2
        cursor.execute("SELECT raw_json FROM killmails WHERE killmail_id=880002")
        assert cursor.fetchone()[0] is None
        cursor.execute("SELECT raw_json FROM killmails WHERE killmail_id=880001")
        old_mail = cursor.fetchone()
        assert (old_mail is not None) == tuning_mode
        if old_mail:
            assert old_mail[0] is None
        cursor.execute("SELECT count(*) FROM killmail_participants WHERE killmail_id=880001")
        assert cursor.fetchone()[0] == int(tuning_mode)
        cursor.execute("SELECT count(*) FROM structure_loss_events WHERE killmail_id=880001")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT count(*) FROM residency_history WHERE entity_id=2000001")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT to_regclass('killmails_2027_01')")
        assert cursor.fetchone()[0] == "killmails_2027_01"
        cursor.execute("SELECT count(*) FROM data_coverage_daily WHERE day='2025-11-29'")
        assert cursor.fetchone()[0] == 1
        cursor.execute("SELECT count(*) FROM archive_import_runs WHERE day='2025-11-29'")
        assert cursor.fetchone()[0] == 1
        cursor.execute(
            "SELECT count(*) FROM maintenance_runs WHERE started_at='2020-01-15T00:00:00Z'"
        )
        assert cursor.fetchone()[0] == 0

        cursor.execute("DELETE FROM killmails WHERE killmail_id=880002")
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id=880001")
        cursor.execute("DELETE FROM killmails WHERE killmail_id=880001")
        cursor.execute("DELETE FROM data_coverage_daily WHERE day='2025-11-29'")
        cursor.execute("DELETE FROM archive_import_runs WHERE source_url='test' AND day BETWEEN '2025-11-29' AND '2026-11-29'")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=880001")
        cursor.execute("DELETE FROM residency_history WHERE entity_id=2000001")
        cursor.execute("DELETE FROM historical_residency_runs WHERE run_key='historical_residency_foundation'")
