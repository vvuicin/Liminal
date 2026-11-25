"""The Live page reads distinct recent public killmails from PostgreSQL."""

import os
from datetime import UTC, datetime, timedelta

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.integration
def test_live_activity_uses_one_hour_event_time_and_distinct_killmails(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import live_activity as routes

    now = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
    systems = [(31009981, "J999981"), (31009982, "J999982"), (31009983, "J999983")]
    events = (
        [(99181000, systems[0][0], now - timedelta(hours=1))]
        + [(99181001 + i, systems[0][0], now - timedelta(minutes=10 - i)) for i in range(9)]
        + [(99181009, systems[0][0], now - timedelta(minutes=3))]
        + [(99181010, systems[0][0], now - timedelta(hours=1, seconds=1))]
        + [(99182000 + i, systems[1][0], now - timedelta(minutes=20 + i)) for i in range(9)]
        + [(99183000 + i, systems[2][0], now - timedelta(minutes=30 + i)) for i in range(11)]
        + [(99183011, systems[2][0], now + timedelta(seconds=1))]
    )
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-11-01')")
        for system_id, name in systems:
            cursor.execute(
                """INSERT INTO wormhole_systems
                   (solar_system_id,j_name,region_id,can_anchor_structures,
                    residency_inference_allowed,source_name,source_version,source_url)
                   VALUES (%s,%s,11000001,true,true,'test','1','test')""",
                (system_id, name),
            )
        for killmail_id, system_id, occurred_at in events:
            cursor.execute(
                """INSERT INTO killmails
                   (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                    payload_hash,normalized_version)
                   VALUES (%s,%s,%s,'test','r2z2','test','v1')""",
                (killmail_id, occurred_at, system_id),
            )
        newest = now - timedelta(minutes=2)
        for index, role in enumerate(("victim", "final_blow", "attacker", "victim")):
            cursor.execute(
                """INSERT INTO killmail_participants
                   (killmail_id,occurred_at,participant_index,role)
                   VALUES (99181009,%s,%s,%s)""",
                (newest, index, role),
            )
        cursor.execute(
            "UPDATE killmails SET total_value_isk=1234567.89 WHERE killmail_id=99181009 AND occurred_at=%s",
            (newest,),
        )
    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(routes, "_utc_now", lambda: now)
    try:
        response = TestClient(app).get("/api/v1/live-activity")
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        body = response.json()
        assert body["window_minutes"] == 60
        assert body["minimum_killmails"] == 10
        assert body["as_of"] == "2026-11-25T12:00:00Z"
        assert [(row["j_name"], row["killmail_count"]) for row in body["systems"]] == [
            ("J999981", 10), ("J999983", 11),
        ]
        assert [item["killmail_id"] for item in body["systems"][0]["killmails"]] == [
            99181009, 99181008, 99181007, 99181006, 99181005,
            99181004, 99181003, 99181002, 99181001, 99181000,
        ]
        assert body["systems"][0]["latest_kill_at"] == "2026-11-25T11:58:00Z"
        assert body["systems"][0]["killmails"][0]["victim_name"] is None
        assert body["systems"][0]["killmails"][0]["total_value"] == 1234567.89
        assert isinstance(body["systems"][0]["killmails"][0]["total_value"], (int, float))

        # A later publication enters the page if its event time is still recent.
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute(
                """INSERT INTO killmails
                   (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                    payload_hash,normalized_version)
                   VALUES (99182010,%s,%s,'test','r2z2','test','v1')""",
                (now - timedelta(minutes=5), systems[1][0]),
            )
        refreshed = TestClient(app).get("/api/v1/live-activity").json()
        assert [(row["j_name"], row["killmail_count"]) for row in refreshed["systems"]] == [
            ("J999981", 10), ("J999982", 10), ("J999983", 11),
        ]
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 99181000 AND 99183999")
            cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 99181000 AND 99183999")
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=ANY(%s)", ([item[0] for item in systems],))
