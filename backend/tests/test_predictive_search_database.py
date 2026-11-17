"""Local prefix suggestions for public corporation and wormhole search."""

import os
from datetime import UTC, datetime, timedelta

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.integration
def test_corporation_suggestions_match_case_insensitive_name_and_ticker_prefixes(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations

    now = datetime(2026, 11, 17, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO corporations(corporation_id,name,is_npc,resolution_status)
               VALUES (29993001,'K162 Agency',false,'resolved'),
                      (29993002,'K162''S',false,'resolved'),
                      (29993003,'The K162',false,'resolved'),
                      (29993004,'Alpha',false,'resolved'),
                      (1999301,'K1 NPC',true,'resolved')"""
        )
        cursor.execute(
            """INSERT INTO corporation_public_profiles
               (corporation_id,ticker,fetched_at,expires_at)
               VALUES (29993004,'K1TR',%s,%s)""",
            (now, now + timedelta(hours=1)),
        )
        connection.commit()
    monkeypatch.setattr(corporations, "connect_database", lambda: psycopg2.connect(url))
    client = TestClient(app)
    try:
        lower = client.get("/api/v1/corporations/suggest", params={"q": "k1"})
        upper = client.get("/api/v1/corporations/suggest", params={"q": "K1"})
        assert lower.status_code == upper.status_code == 200
        assert lower.json() == upper.json()
        assert [(row["corporation_id"], row["name"]) for row in lower.json()["matches"]] == [
            (29993001, "K162 Agency"), (29993002, "K162'S"), (29993004, "Alpha"),
        ]
        assert client.get("/api/v1/corporations/suggest", params={"q": "k1%"}).json()["matches"] == []
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM corporation_public_profiles WHERE corporation_id=29993004")
            cursor.execute("DELETE FROM corporations WHERE corporation_id IN (29993001,29993002,29993003,29993004,1999301)")


@pytest.mark.integration
def test_system_suggestions_match_case_insensitive_j_code_and_thera_prefixes(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import systems

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (31009301,'J876543',11000001,true,true,'test','test','test'),
                      (31009302,'J876544',11000001,true,true,'test','test','test'),
                      (31009303,'J221234',11000001,true,true,'test','test','test'),
                      (31009304,'Thera',11000001,false,true,'test','test','test')"""
        )
        connection.commit()
    monkeypatch.setattr(systems, "connect_database", lambda: psycopg2.connect(url))
    client = TestClient(app)
    try:
        lower = client.get("/api/v1/systems/suggest", params={"q": "j876"})
        upper = client.get("/api/v1/systems/suggest", params={"q": "J876"})
        assert lower.status_code == upper.status_code == 200
        assert lower.json() == upper.json()
        assert [(row["solar_system_id"], row["j_name"]) for row in lower.json()["matches"]] == [
            (31009301, "J876543"), (31009302, "J876544"),
        ]
        assert [row["j_name"] for row in client.get(
            "/api/v1/systems/suggest", params={"q": "876543"}).json()["matches"]] == ["J876543"]
        assert (31009304, "Thera") in [
            (row["solar_system_id"], row["j_name"])
            for row in client.get("/api/v1/systems/suggest", params={"q": "th"}).json()["matches"]
        ]
        assert client.get("/api/v1/systems/suggest", params={"q": "j876%"}).json()["matches"] == []
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id IN (31009301,31009302,31009303,31009304)")
