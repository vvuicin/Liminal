"""Timeline dates follow today's report cutoff, independently of archive lag."""

import os
from datetime import UTC, date, datetime

import psycopg2
import pytest

from app.api.routes import systems


@pytest.mark.integration
def test_timeline_keeps_retained_archive_start_and_recent_ingested_facts(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    system_id, corporation_id = 31009689, 21009689
    observed_at = datetime(2026, 11, 16, 12, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT day,source_url,status,completed_at,error FROM archive_import_runs")
        original_archives = cursor.fetchall()
        try:
            cursor.execute("DELETE FROM archive_import_runs")
            cursor.execute("""INSERT INTO archive_import_runs(day,source_url,status)
                VALUES ('2025-11-12','test','completed'),('2026-11-13','test','completed'),
                       ('2025-11-11','test','failed')""")
            cursor.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
                residency_inference_allowed,can_anchor_structures,source_name,source_version,source_url)
                VALUES (%s,'J996689',11000001,true,true,'test','test','test')""", (system_id,))
            cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-11-01')")
            cursor.execute("""INSERT INTO structure_loss_events(killmail_id,occurred_at,
                solar_system_id,owner_corporation_id,structure_type_id,structure_tier)
                VALUES (9906689,'2026-11-15 18:00+00',%s,%s,35832,'high_residency')""",
                (system_id, corporation_id))
            cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
            ruleset_id = cursor.fetchone()[0]
            cursor.execute("""INSERT INTO structure_loss_correlations
                (killmail_id,affected_corporation_id,correlation_kind,
                 eligible_for_assessment,rationale,computed_at,ruleset_id)
                VALUES (9906689,21009690,'same_alliance_resident',true,'{}',now(),%s)""",
                (ruleset_id,))
            cursor.execute("""INSERT INTO eviction_events
                (affected_corporation_id,structure_owner_corp_ids,solar_system_id,
                 first_loss_at,last_loss_at,status,confidence,rationale,ruleset_id)
                VALUES (21009690,ARRAY[%s]::bigint[],%s,
                 '2026-11-15 18:00+00','2026-11-15 18:00+00',
                 'likely_evicted',.7,'{}',%s) RETURNING event_id""",
                (corporation_id, system_id, ruleset_id))
            shared_event_id = cursor.fetchone()[0]
            cursor.execute("""INSERT INTO eviction_event_structure_losses
                (event_id,killmail_id,ruleset_id) VALUES (%s,9906689,%s)""",
                (shared_event_id, ruleset_id))
            cursor.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day)
                VALUES (%s,%s,'2026-11-12'),(%s,%s,'2026-11-17')""",
                (corporation_id, system_id, corporation_id, system_id))
            # Recent events have not necessarily reached daily aggregation yet.
            for index, timestamp in enumerate([
                '2026-11-12 18:00+00', '2026-11-14 18:00+00',
                '2026-11-16 11:00+00', '2026-11-17 11:00+00',
                '2026-11-16 13:00+00',
            ]):
                cursor.execute("""INSERT INTO killmails(killmail_id,occurred_at,solar_system_id,
                    killmail_hash,source_name,payload_hash,normalized_version)
                    VALUES (%s,%s,%s,'test','r2z2','test','test')""",
                    (9906690 + index, timestamp, system_id))
                cursor.execute("""INSERT INTO killmail_participants(killmail_id,occurred_at,
                    participant_index,role,character_id,corporation_id,event_corporation_id)
                    VALUES (%s,%s,0,'victim',9006689,21009688,%s)""",
                    (9906690 + index, timestamp, corporation_id))
            connection.commit()
            monkeypatch.setattr(systems, "connect_database", lambda: psycopg2.connect(url))
            monkeypatch.setattr(systems, "_utc_now", lambda: observed_at)
            timeline = systems.system_report("J996689")["activity_timeline"]
            assert timeline["start_day"] == date(2025, 11, 12)
            assert timeline["end_day"] == date(2026, 11, 16)
            by_corporation = {row["corporation_id"]: row for row in timeline["corporations"]}
            assert by_corporation[corporation_id] == {
                "corporation_id": corporation_id, "corporation_name": None,
                "active_days": [date(2026, 11, 12), date(2026, 11, 14), date(2026, 11, 16)],
                "structure_loss_days": [date(2026, 11, 15)],
            }
            assert by_corporation[21009690]["structure_loss_days"] == []
            assert systems._load_activity_timeline(
                cursor, system_id=system_id, corporation_ids=[corporation_id],
                start_day=date(2026, 11, 14),
                observed_at=datetime(2026, 11, 16, 10, tzinfo=UTC),
            ) == {corporation_id: [date(2026, 11, 14)]}
            assert systems._load_activity_timeline(
                cursor, system_id=system_id, corporation_ids=[21009688],
                start_day=date(2025, 11, 12), observed_at=observed_at,
            ) == {}
        finally:
            connection.rollback()
            cursor.execute("DELETE FROM eviction_event_structure_losses WHERE event_id=%s", (shared_event_id,))
            cursor.execute("DELETE FROM eviction_events WHERE event_id=%s", (shared_event_id,))
            cursor.execute("DELETE FROM structure_loss_correlations WHERE killmail_id=9906689")
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 9906690 AND 9906694")
            cursor.execute("DELETE FROM killmails WHERE solar_system_id=%s", (system_id,))
            cursor.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s", (system_id,))
            cursor.execute("DELETE FROM structure_loss_events WHERE solar_system_id=%s", (system_id,))
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
            cursor.execute("DELETE FROM archive_import_runs")
            cursor.executemany("""INSERT INTO archive_import_runs
                (day,source_url,status,completed_at,error) VALUES (%s,%s,%s,%s,%s)""", original_archives)
            connection.commit()
