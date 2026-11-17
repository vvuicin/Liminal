"""The historical view advances by available archives, including source gaps."""

import os
from datetime import date

import psycopg2
import pytest

from app.history.window import archive_window_start
from app.history.prune import prune_history_window
from app.api.routes.systems import system_report
from app.api.routes.residency_history import corporation_history


@pytest.mark.integration
def test_rolling_cutoff_clips_ongoing_history_and_expires_ended_and_evictions(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,
                has_npc_stations,residency_inference_allowed,
                source_name,source_version,source_url)
               VALUES (31009991,'J199991',11000001,true,false,true,'test','test','test')"""
        )
        cursor.execute(
            """INSERT INTO archive_import_runs(day,source_url,status)
               SELECT d::date,'test','completed' FROM
               generate_series('2032-01-01'::date,'2032-12-31'::date,interval '1 day') d
               WHERE d::date <> '2032-07-13'::date"""
        )
        assert archive_window_start(connection) == date(2032, 1, 1)
        cursor.execute(
            """INSERT INTO residency_history
               (entity_type,entity_id,solar_system_id,valid_from,valid_to,status,
                confidence,summary_evidence,config_version,first_observed_at,last_observed_at)
               VALUES
               ('corporation',20009991,31009991,'2032-01-01',NULL,'current_resident',.8,'{}','test','2032-01-01','2032-12-30'),
               ('corporation',20009992,31009991,'2032-01-01','2032-01-01','likely_evicted',.8,'{}','test','2032-01-01','2032-01-01')"""
        )
        cursor.execute(
            """INSERT INTO residency_observations
               (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
                score,confidence,disposition,config_version)
               VALUES ('corporation',20009991,31009991,'2032-01-01','2032-01-01','2032-01-01',.8,.8,'resident','test')"""
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier)
               VALUES (8899991,'2032-01-01',31009991,20009992,35832,'high_residency')"""
        )
        cursor.execute(
            """INSERT INTO eviction_events
               (affected_corporation_id,structure_owner_corp_ids,solar_system_id,
                first_loss_at,last_loss_at,status,confidence,rationale)
               VALUES (20009992,ARRAY[20009992],31009991,
                '2032-01-01','2032-01-01','likely_evicted',.8,'{}')
               RETURNING event_id"""
        )
        event_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO eviction_event_structure_losses(event_id,killmail_id) VALUES (%s,8899991)",
            (event_id,),
        )
        cursor.execute(
            """INSERT INTO archive_import_runs(day,source_url,status)
               VALUES ('2033-01-01','test','completed')"""
        )
        cutoff = archive_window_start(connection)
        assert cutoff == date(2032, 1, 2)
        prune_history_window(connection, cutoff, "legacy")
        cursor.execute("SELECT valid_from,first_observed_at,status,summary_evidence FROM residency_history WHERE entity_id=20009991")
        from_day, first_seen, status, evidence = cursor.fetchone()
        assert from_day.date() == cutoff
        assert first_seen.date() == cutoff
        assert status == "current_resident"
        assert evidence["window_limited"] is True
        # The public report must preserve the boundary even if a legacy row
        # lacks the derived marker in its stored evidence.
        cursor.execute(
            "UPDATE residency_history SET summary_evidence='{}' WHERE entity_id=20009991"
        )
        cursor.execute("SELECT count(*) FROM residency_history WHERE entity_id=20009992")
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT count(*) FROM residency_observations WHERE entity_id=20009991")
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT count(*) FROM eviction_events WHERE event_id=%s", (event_id,))
        assert cursor.fetchone()[0] == 0
        connection.commit()
        monkeypatch.setattr(
            "app.api.routes.systems.connect_database", lambda: psycopg2.connect(url)
        )
        monkeypatch.setattr(
            "app.api.routes.residency_history.connect_database",
            lambda: psycopg2.connect(url),
        )
        report = system_report("J199991")
        assert report["historical_residents"][0]["valid_from"].date() == cutoff
        assert report["historical_residents"][0]["last_active_at"].date() == date(2032, 12, 30)  # Clipping the start preserves the stored last observation.
        assert report["historical_residents"][0]["evidence"]["window_limited"] is True
        assert report["observed_facts"]["structure_losses"] == []
        assert "eviction_events" not in report
        assert report["possible_past_residents"] == []
        episodes = corporation_history(20009991, limit=100)["episodes"]
        assert len(episodes) == 1 and episodes[0]["valid_from"].date() == cutoff
        assert corporation_history(20009992, limit=100)["episodes"] == []
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=8899991")
        cursor.execute("DELETE FROM residency_history WHERE entity_id=20009991")
        cursor.execute("DELETE FROM archive_import_runs WHERE source_url='test' AND day BETWEEN '2032-01-01' AND '2033-01-01'")
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=31009991")
