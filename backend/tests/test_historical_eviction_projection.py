"""A candidate history cannot rewrite the active view or borrow later residents."""

import os
from datetime import UTC, date, datetime

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.api.routes import systems as systems_routes
from app.main import app
from app.evictions.materialize import refresh_structure_loss_correlations
from app.evictions.materialize_events import refresh_eviction_events
from app.history.materialize import _close_inactive_history


@pytest.mark.integration
def test_candidate_correlations_use_only_their_own_pre_loss_residents() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id, earlier, later = 31009881, 21009881, 21009882
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J988881',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO corporations(corporation_id,is_npc)
               VALUES (%s,false),(%s,false)""",
            (earlier, later),
        )
        cursor.execute(
            """INSERT INTO residency_observations
               (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
                score,confidence,disposition,config_version,ruleset_id)
               VALUES
                 ('corporation',%s,%s,'2026-09-16T00:00:00Z','2026-06-19','2026-09-16',
                  90,.9,'resident','corp-residency-v11','candidate'),
                 ('corporation',%s,%s,'2026-10-10T00:00:00Z','2026-07-13','2026-10-10',
                  95,.9,'resident','corp-residency-v11','candidate'),
                 ('corporation',%s,%s,'2026-09-16T00:00:00Z','2026-06-19','2026-09-16',
                  99,.9,'resident','corp-residency-v11','legacy')""",
            (earlier, system_id, later, system_id, later, system_id),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier,co_defender_corp_ids)
               VALUES
                 (9989881,'2026-09-18T23:00:00Z',%s,21009883,1,
                  'medium_utility',ARRAY[%s,%s]::bigint[]),
                 (9989882,'2026-09-18T23:30:00Z',%s,21009883,2,
                  'low_poco_pos',ARRAY[%s,%s]::bigint[])""",
            (system_id, earlier, later, system_id, earlier, later),
        )
        connection.commit()
        refresh_structure_loss_correlations(
            connection, ruleset_id="candidate",
            as_of=datetime(2026, 10, 20, tzinfo=UTC),
        )
        cursor.execute(
            """SELECT killmail_id,affected_corporation_id,eligible_for_assessment
               FROM structure_loss_correlations WHERE ruleset_id='candidate'
               AND killmail_id IN (9989881,9989882) ORDER BY killmail_id"""
        )
        assert cursor.fetchall() == [(9989881, earlier, True), (9989882, None, False)]
        cursor.execute(
            "SELECT count(*) FROM structure_loss_correlations WHERE ruleset_id='legacy' AND killmail_id IN (9989881,9989882)"
        )
        assert cursor.fetchone()[0] == 0
        refresh_eviction_events(
            connection, ruleset_id="candidate",
            as_of=datetime(2026, 10, 20, tzinfo=UTC),
        )
        cursor.execute(
            """SELECT ruleset_id,affected_corporation_id FROM eviction_events
               WHERE solar_system_id=%s""",
            (system_id,),
        )
        assert cursor.fetchall() == [("candidate", earlier)]
        cursor.execute(
            """DELETE FROM eviction_assessments WHERE event_id IN
               (SELECT event_id FROM eviction_events WHERE solar_system_id=%s)""",
            (system_id,),
        )
        cursor.execute(
            """DELETE FROM eviction_event_structure_losses WHERE event_id IN
               (SELECT event_id FROM eviction_events WHERE solar_system_id=%s)""",
            (system_id,),
        )
        cursor.execute("DELETE FROM eviction_events WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM structure_loss_correlations WHERE killmail_id IN (9989881,9989882)")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id IN (9989881,9989882)")
        cursor.execute("DELETE FROM residency_observations WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM corporations WHERE corporation_id IN (%s,%s)", (earlier, later))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))


@pytest.mark.integration
def test_uncovered_days_do_not_end_candidate_residency() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id, resident = 31009880, 21009880
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J988880',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO residency_history
               (entity_type,entity_id,solar_system_id,valid_from,status,confidence,
                summary_evidence,config_version,last_observed_at,ruleset_id)
               VALUES ('corporation',%s,%s,'2026-09-16T00:00:00Z',
                 'current_resident',.9,'{}','corp-residency-v11',
                 '2026-09-16T00:00:00Z','candidate')""",
            (resident, system_id),
        )
        _close_inactive_history(cursor, date(2026, 10, 20), ruleset_id="candidate")
        cursor.execute(
            "SELECT status FROM residency_history WHERE entity_id=%s AND solar_system_id=%s",
            (resident, system_id),
        )
        assert cursor.fetchone()[0] == "current_resident"
        cursor.execute("DELETE FROM residency_history WHERE entity_id=%s AND solar_system_id=%s", (resident, system_id))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))


@pytest.mark.integration
def test_public_report_switches_history_only_when_active_pointer_changes(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009879
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J988879',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO residency_history
               (entity_type,entity_id,solar_system_id,valid_from,status,confidence,
                summary_evidence,config_version,ruleset_id)
               VALUES
                 ('corporation',21009878,%s,'2026-08-01T00:00:00Z',
                  'current_resident',.8,'{}','corp-residency-v11','legacy'),
                 ('corporation',21009879,%s,'2026-09-01T00:00:00Z',
                  'current_resident',.9,'{}','corp-residency-v11','candidate')""",
            (system_id, system_id),
        )
        connection.commit()
    monkeypatch.setattr(systems_routes, "connect_database", lambda: psycopg2.connect(url))
    client = TestClient(app)
    assert [row["corporation_id"] for row in client.get("/api/v1/systems/J988879").json()["historical_residents"]] == [21009878]
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='candidate' WHERE singleton=true")
    assert [row["corporation_id"] for row in client.get("/api/v1/systems/J988879").json()["historical_residents"]] == [21009879]
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='legacy' WHERE singleton=true")
        cursor.execute("DELETE FROM residency_history WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
