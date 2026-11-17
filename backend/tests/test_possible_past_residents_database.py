"""Structure-only reports do not imply a confirmed resident or eviction."""

import os

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.api.routes import systems as systems_routes
from app.main import app


@pytest.mark.integration
def test_home_capable_losses_surface_possible_past_residents_only(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009891
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J989891',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO corporations(corporation_id,name,resolution_status,is_npc)
               VALUES (21009891,'Athanor Homes','resolved',false),
                      (21009892,'Tower Homes','resolved',false),
                      (21009893,'POCO Owner','resolved',false)"""
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier)
               VALUES
                 (9989891,'2026-08-01T12:00:00Z',%s,21009891,35835,'high_residency'),
                 (9989892,'2026-08-02T12:00:00Z',%s,21009892,12235,'medium_utility'),
                 (9989893,'2026-08-03T12:00:00Z',%s,21009893,2233,'low_poco_pos')""",
            (system_id, system_id, system_id),
        )
        cursor.execute(
            """INSERT INTO eviction_events
               (affected_corporation_id,structure_owner_corp_ids,solar_system_id,
                first_loss_at,last_loss_at,status,confidence,rationale)
               VALUES (21009893,ARRAY[21009893]::bigint[],%s,
                 '2026-08-03T12:00:00Z','2026-08-03T12:00:00Z',
                 'structure_lost',0.1,'{}') RETURNING event_id""",
            (system_id,),
        )
        low_event_id = cursor.fetchone()[0]
        cursor.execute(
            "INSERT INTO eviction_event_structure_losses(event_id,killmail_id) VALUES (%s,9989893)",
            (low_event_id,),
        )
        connection.commit()
    monkeypatch.setattr(systems_routes, "connect_database", lambda: psycopg2.connect(url))
    report = TestClient(app).get("/api/v1/systems/J989891")
    assert report.status_code == 200
    payload = report.json()
    assert {row["corporation_name"] for row in payload["possible_past_residents"]} == {
        "Athanor Homes", "Tower Homes"
    }
    assert {row["structure_tier"] for row in payload["observed_facts"]["structure_losses"]} == {
        "high_residency", "medium_utility"
    }
    assert payload["observed_facts"]["public_structure_loss_count"] == 2
    assert "eviction_events" not in payload
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("DELETE FROM eviction_event_structure_losses WHERE event_id=%s", (low_event_id,))
        cursor.execute("DELETE FROM eviction_events WHERE event_id=%s", (low_event_id,))
        cursor.execute("DELETE FROM structure_loss_events WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM corporations WHERE corporation_id BETWEEN 21009891 AND 21009893")
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
