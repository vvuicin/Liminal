import os
from datetime import UTC, date, datetime, timedelta

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.api.routes import systems as systems_routes
from app.api.routes import corporations as corporations_routes
from app.main import app
from app.residency.materialize import refresh_corporation_residency_scores


@pytest.mark.integration
def test_recent_feed_includes_structure_kill_without_scored_resident_corporation() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009993
    killmail_id = 88009980
    occurred_at = datetime(2026, 11, 15, 9, 34, tzinfo=UTC)
    observed_at = occurred_at + timedelta(hours=2)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (occurred_at.date(),))
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J135703',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO killmails
               (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,payload_hash,normalized_version)
               VALUES (%s,%s,%s,'test','r2z2','test','test')""",
            (killmail_id, occurred_at, system_id),
        )
        cursor.execute(
            """INSERT INTO killmail_participants
               (killmail_id,occurred_at,participant_index,role,corporation_id,ship_type_id)
               VALUES (%s,%s,0,'victim',98413921,33468),
                      (%s,%s,1,'final_blow',98804568,35833)""",
            (killmail_id, occurred_at, killmail_id, occurred_at),
        )
        connection.commit()
        try:
            interactions = systems_routes._load_recent_interactions(
                cursor, system_id=system_id, observed_at=observed_at,
            )
            assert [preview["killmail_id"] for group in interactions
                    for preview in group["killmails"]] == [killmail_id]
            assert interactions[0]["corporation_id"] == 98804568
            assert interactions[0]["killmails"][0]["ship_type_id"] == 33468
        finally:
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id=%s", (killmail_id,))
            cursor.execute("DELETE FROM killmails WHERE killmail_id=%s", (killmail_id,))
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
            connection.commit()


@pytest.mark.integration
def test_recent_feed_does_not_drop_a_twenty_fifth_corporation() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009992
    occurred_at = datetime(2026, 11, 15, 9, 34, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (occurred_at.date(),))
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J135704',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO killmails
               (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                payload_hash,normalized_version)
               SELECT 88010000+g,%s,%s,'test','r2z2','test','test'
               FROM generate_series(1,25) AS g""",
            (occurred_at, system_id),
        )
        cursor.execute(
            """INSERT INTO killmail_participants
               (killmail_id,occurred_at,participant_index,role,corporation_id)
               SELECT 88010000+g,%s,0,'final_blow',21010000+g
               FROM generate_series(1,25) AS g""",
            (occurred_at,),
        )
        connection.commit()
        try:
            interactions = systems_routes._load_recent_interactions(
                cursor, system_id=system_id, observed_at=occurred_at + timedelta(hours=2),
            )
            assert len(interactions) == 25
            assert sum(item["opposing_killmails"] for item in interactions) == 25
        finally:
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 88010001 AND 88010025")
            cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 88010001 AND 88010025")
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
            connection.commit()


@pytest.mark.integration
def test_system_api_uses_materialized_scores_and_honors_eligibility(
    monkeypatch,
) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    resident_system_id = 31009999
    shattered_system_id = 31009998
    empty_system_id = 31009995
    thera_system_id = 31000005
    resident_corporation_id = 21009999
    shattered_corporation_id = 21009998
    thera_corporation_id = 21009997
    below_threshold_corporation_id = 21009996
    single_day_opponent_id = 21009994
    multi_day_opponent_id = 21009993
    as_of = date(2026, 10, 30)
    report_time = datetime(2026, 10, 30, 18, tzinfo=UTC)
    activity_days = (
        date(2026, 8, 21), date(2026, 8, 28), date(2026, 9, 4), date(2026, 9, 11),
        date(2026, 9, 18), date(2026, 9, 25), date(2026, 10, 2), date(2026, 10, 22),
    )

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,is_shattered,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES
                 (%s,'J123456',11000001,false,true,false,true,'test','test','test'),
                 (%s,'J654321',11000001,true,false,false,true,'test','test','test'),
                 (%s,'J111112',11000001,false,true,false,true,'test','test','test')""",
            (resident_system_id, shattered_system_id, empty_system_id),
        )
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'Thera',11000001,false,true,true,'test','test','test')
               ON CONFLICT (solar_system_id) DO UPDATE SET
                 can_anchor_structures=EXCLUDED.can_anchor_structures,
                 has_npc_stations=EXCLUDED.has_npc_stations,
                 residency_inference_allowed=EXCLUDED.residency_inference_allowed""",
            (thera_system_id,),
        )
        cursor.execute(
            """INSERT INTO reference_imports
               (source_name,source_version,source_url,payload_sha256,retrieved_at)
               VALUES ('test-map','test','test','test-map',%s)
               RETURNING reference_import_id""",
            (report_time,),
        )
        map_reference_id = cursor.fetchone()[0]
        cursor.execute(
            """INSERT INTO wormhole_celestials
               (celestial_id,solar_system_id,kind,type_id,type_name,orbit_id,
                celestial_index,orbit_index,position_x,position_y,position_z,
                reference_import_id)
               VALUES
                 (40009991,%s,'star',45041,'Sun A0 (Blue Small)',NULL,NULL,NULL,
                  10,20,30,%s),
                 (40009992,%s,'planet',2016,'Planet (Barren)',40009991,1,NULL,
                  149597870710,20,30,%s),
                 (40009993,%s,'moon',14,'Moon',40009992,1,1,
                  149697870710,20,30,%s),
                 (40009994,%s,'planet',2016,'Planet without a position',40009991,2,NULL,
                  NULL,20,30,%s)""",
            (
                resident_system_id, map_reference_id,
                resident_system_id, map_reference_id,
                resident_system_id, map_reference_id,
                resident_system_id, map_reference_id,
            ),
        )
        for month in (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)):
            cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (month,))
        for day in activity_days:
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,1,1,1,ARRAY[21001]::bigint[])""",
                (resident_corporation_id, resident_system_id, day),
            )
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,3,2,3,ARRAY[21002]::bigint[])""",
                (shattered_corporation_id, shattered_system_id, day),
            )
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,1,1,1,ARRAY[21003]::bigint[])""",
                (thera_corporation_id, thera_system_id, day),
            )
        for day in activity_days[:2]:
            cursor.execute(
                """INSERT INTO corp_system_daily
                   (corporation_id,solar_system_id,day,kills,losses,utility_losses,encounters,active_pilot_ids)
                   VALUES (%s,%s,%s,100,100,100,200,ARRAY[21004,21005,21006]::bigint[])""",
                (below_threshold_corporation_id, resident_system_id, day),
            )
        for offset in range(90):
            coverage_day = as_of - timedelta(days=offset)
            for system_id in (resident_system_id, shattered_system_id, thera_system_id):
                cursor.execute(
                    """INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
                       VALUES (%s,%s,true)""",
                    (system_id, coverage_day),
                )
        connection.commit()
        refresh_corporation_residency_scores(connection, as_of=as_of)
        for killmail_id, occurred_at, opponent_id in (
            (88009991, datetime(2026, 10, 29, 17, 59, tzinfo=UTC), multi_day_opponent_id),
            (88009992, datetime(2026, 10, 29, 20, tzinfo=UTC), multi_day_opponent_id),
            (88009993, datetime(2026, 10, 30, 12, tzinfo=UTC), multi_day_opponent_id),
            (88009994, datetime(2026, 10, 30, 15, tzinfo=UTC), single_day_opponent_id),
            (88009995, datetime(2026, 10, 30, 18, 1, tzinfo=UTC), single_day_opponent_id),
        ):
            cursor.execute(
                """INSERT INTO killmails
                   (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,payload_hash,normalized_version)
                   VALUES (%s,%s,%s,'test','test','test','test')""",
                (killmail_id, occurred_at, resident_system_id),
            )
            cursor.execute(
                """INSERT INTO killmail_participants
                   (killmail_id,occurred_at,participant_index,role,corporation_id,ship_type_id)
                   VALUES (%s,%s,0,'victim',%s,587),(%s,%s,1,'final_blow',%s,29984)""",
                (killmail_id, occurred_at, resident_corporation_id,
                 killmail_id, occurred_at, opponent_id),
            )
        connection.commit()

    monkeypatch.setattr(
        systems_routes, "connect_database", lambda: psycopg2.connect(url)
    )
    monkeypatch.setattr(
        corporations_routes, "connect_database", lambda: psycopg2.connect(url)
    )
    monkeypatch.setattr(systems_routes, "_utc_now", lambda: report_time, raising=False)
    client = TestClient(app)
    response = client.get("/api/v1/systems/J123456")
    assert response.status_code == 200
    payload = response.json()
    assert payload["recent_interactions_as_of"] == "2026-10-30T18:00:00Z"
    assert payload["system"]["j_name"] == "J123456"
    assert payload["system"]["celestial_layout"] == [
        {
            "celestial_id": 40009991,
            "kind": "star",
            "type_name": "Sun A0 (Blue Small)",
            "orbit_id": None,
            "celestial_index": None,
            "orbit_index": None,
            "position_x": 10.0,
            "position_y": 20.0,
            "position_z": 30.0,
        },
        {
            "celestial_id": 40009992,
            "kind": "planet",
            "type_name": "Planet (Barren)",
            "orbit_id": 40009991,
            "celestial_index": 1,
            "orbit_index": None,
            "position_x": 149597870710.0,
            "position_y": 20.0,
            "position_z": 30.0,
        },
        {
            "celestial_id": 40009993,
            "kind": "moon",
            "type_name": "Moon",
            "orbit_id": 40009992,
            "celestial_index": 1,
            "orbit_index": 1,
            "position_x": 149697870710.0,
            "position_y": 20.0,
            "position_z": 30.0,
        },
    ]
    assert (
        payload["current_likely_residents"][0]["corporation_id"]
        == resident_corporation_id
    )
    assert payload["score_version"] == "corp-residency-v11"
    assert payload["coverage"]["covered_system_days"] == 90
    assert payload["activity_timeline"]["start_day"] == "2026-08-02"
    assert payload["activity_timeline"]["end_day"] == "2026-10-30"
    assert payload["activity_timeline"]["corporations"] == [
        {
            "corporation_id": resident_corporation_id,
            "corporation_name": None,
            "active_days": [item.isoformat() for item in activity_days] + ["2026-10-29", "2026-10-30"],
            "structure_loss_days": [],
            "owned_structure_loss_days": [],
        }
    ]
    displayed_ids = {
        candidate["corporation_id"]
        for group in (payload["current_likely_residents"], payload["recent_interactions"])
        for candidate in group
    }
    assert below_threshold_corporation_id not in displayed_ids
    assert [item["corporation_id"] for item in payload["recent_interactions"]] == [
        single_day_opponent_id, multi_day_opponent_id,
    ]
    interaction = payload["recent_interactions"][1]
    assert interaction["corporation_id"] == multi_day_opponent_id
    assert interaction["opposing_killmails"] == 2
    assert interaction["interaction_days"] == 2
    assert interaction["latest_interaction_at"] == "2026-10-30T12:00:00Z"
    assert interaction["killmail_ids"] == [88009993, 88009992]
    assert [preview["killmail_id"] for preview in interaction["killmails"]] == [
        88009993,
        88009992,
    ]
    assert interaction["killmails"][0]["ship_type_id"] == 587
    assert interaction["killmails"][0]["victim_corporation_name"] is None
    assert interaction["killmails"][0]["final_blow_corporation_name"] is None
    assert interaction["killmails"][0]["victim_corporation_id"] == resident_corporation_id
    assert interaction["killmails"][0]["final_blow_corporation_id"] == multi_day_opponent_id
    feed_response = client.get("/api/v1/systems/J123456/recent-interactions")
    assert feed_response.status_code == 200
    feed = feed_response.json()
    assert feed["recent_interactions_as_of"] == "2026-10-30T18:00:00Z"
    assert [item["corporation_id"] for item in feed["recent_interactions"]] == [
        single_day_opponent_id, multi_day_opponent_id,
    ]
    candidate = payload["current_likely_residents"][0]
    assert set(candidate) == {
        "corporation_id", "corporation_name", "alliance", "score", "confidence", "disposition",
        "active_days", "active_weeks", "unique_pilots", "local_losses", "coverage",
        "persistence", "resident_conflict", "activity_window", "last_active_at", "limitations", "computed_at",
    }

    empty_response = client.get("/api/v1/systems/J111112")
    assert empty_response.status_code == 200
    empty_payload = empty_response.json()
    assert empty_payload["current_likely_residents"] == []
    assert empty_payload["recent_interactions"] == []
    assert empty_payload["system"]["celestial_layout"] == []
    assert empty_payload["empty_state_message"] == "No groups met the minimum three-day activity threshold."

    thera_response = client.get("/api/v1/systems/Thera")
    assert thera_response.status_code == 200
    thera_payload = thera_response.json()
    assert thera_payload["system"]["can_anchor_structures"] is False
    assert thera_payload["system"]["has_npc_stations"] is True
    assert thera_payload["system"]["residency_inference_allowed"] is True
    assert (
        thera_payload["current_likely_residents"][0]["corporation_id"]
        == thera_corporation_id
    )

    shattered_response = client.get("/api/v1/systems/J654321")
    assert shattered_response.status_code == 200
    shattered_payload = shattered_response.json()
    assert shattered_payload["system"]["can_anchor_structures"] is False
    assert shattered_payload["system"]["is_shattered"] is True
    assert shattered_payload["system"]["residency_inference_allowed"] is True
    assert shattered_payload["current_likely_residents"][0]["corporation_id"] == shattered_corporation_id
    assert not any("residency-ineligible" in item for item in shattered_payload["limitations"])
    corporation_response = client.get(f"/api/v1/corporations/{shattered_corporation_id}")
    assert corporation_response.status_code == 200
    assert [item["j_name"] for item in corporation_response.json()["current_resident_systems"]] == ["J654321"]

    malformed_response = client.get("/api/v1/systems/not-a-j-system")
    assert malformed_response.status_code == 422

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM killmail_participants WHERE killmail_id BETWEEN 88009991 AND 88009995"
        )
        cursor.execute(
            "DELETE FROM killmails WHERE killmail_id BETWEEN 88009991 AND 88009995"
        )
        cursor.execute(
            "DELETE FROM corp_residency_scores WHERE config_version='corp-residency-v11'"
        )
        cursor.execute(
            "DELETE FROM corp_system_daily WHERE solar_system_id IN (%s,%s,%s,%s)",
            (resident_system_id, shattered_system_id, thera_system_id, empty_system_id),
        )
        cursor.execute(
            "DELETE FROM data_coverage_daily WHERE solar_system_id IN (%s,%s,%s,%s)",
            (resident_system_id, shattered_system_id, thera_system_id, empty_system_id),
        )
        cursor.execute(
            "DELETE FROM wormhole_systems WHERE solar_system_id IN (%s,%s,%s)",
            (resident_system_id, shattered_system_id, empty_system_id),
        )
        cursor.execute(
            "DELETE FROM reference_imports WHERE reference_import_id=%s",
            (map_reference_id,),
        )
