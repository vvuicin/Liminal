"""Character search and residency are backed by real, isolated PostgreSQL."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg2
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg2 import sql
from sqlalchemy.engine import make_url

from app.api.routes import characters, search
from app.esi.client import EsiResponseError, TransportResponse
from app.main import app


@pytest.fixture(scope="module")
def character_database_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    name = f"liminal_character_test_{uuid4().hex}"
    isolated = make_url(url).set(database=name).render_as_string(hide_password=False)
    admin = psycopg2.connect(url)
    admin.autocommit = True
    try:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("DATABASE_URL", isolated)
            backend = Path(__file__).resolve().parents[1]
            config = Config(str(backend / "alembic.ini"))
            config.set_main_option("script_location", str(backend / "migrations"))
            command.upgrade(config, "head")
            yield isolated
    finally:
        with admin.cursor() as cursor:
            cursor.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        admin.close()


@pytest.mark.integration
def test_character_prefix_and_exact_name_use_local_index_without_esi(character_database_url, monkeypatch):
    url = character_database_url
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO characters(character_id,name) VALUES (90009991,'Quiet Pilot')")
    monkeypatch.setattr(characters, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(search, "suggest_characters", characters.suggest_characters)
    monkeypatch.setattr(search, "search_characters", characters.search_characters)
    monkeypatch.setattr(characters.esi_client, "resolve_ids", lambda names: (_ for _ in ()).throw(
        AssertionError("exact local character must not call ESI")))
    client = TestClient(app)
    suggestion = client.get("/api/v1/characters/suggest", params={"q": "qUi"})
    assert suggestion.status_code == 200
    assert suggestion.json()["matches"] == [{"character_id": 90009991, "name": "Quiet Pilot"}]
    assert client.get("/api/v1/characters/search", params={"q": "quiet pilot"}).json()["matches"][0]["character_id"] == 90009991


@pytest.mark.integration
def test_character_report_excludes_corporation_only_home_and_keeps_direct_past(character_database_url, monkeypatch):
    url = character_database_url
    now = datetime.now(UTC).replace(microsecond=0)
    day = now.date()
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day,))
        cursor.execute("""INSERT INTO wormhole_systems
          (solar_system_id,j_name,region_id,can_anchor_structures,residency_inference_allowed,
           source_name,source_version,source_url)
          VALUES (31009991,'J900001',11000001,true,true,'test','test','test'),
                 (31009992,'J900002',11000001,true,true,'test','test','test'),
                 (31009993,'J900003',11000001,true,true,'test','test','test')""")
        cursor.execute("INSERT INTO characters(character_id,name) VALUES (90009992,'Direct Pilot')")
        cursor.execute("""INSERT INTO character_system_daily
          (character_id,solar_system_id,day,encounters,kills)
          VALUES (90009992,31009991,%s,1,1),(90009992,31009992,%s,1,1),
                 (90009992,31009993,%s,1,1)""", (day, day, day))
        cursor.execute("""INSERT INTO residency_observations
          (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
           direct_score,corporation_score,score,confidence,disposition,config_version,ruleset_id)
          VALUES ('character',90009992,31009991,%s,%s,%s,60,0,60,0.8,'resident','character-history-v1','legacy'),
                 ('character',90009992,31009992,%s,%s,%s,10,80,40,0.4,'resident','character-history-v1','legacy'),
                 ('character',90009992,31009993,%s,%s,%s,60,0,60,0.6,'resident','character-history-v1','legacy')""",
                       (now, day-timedelta(days=20), day, now, day-timedelta(days=20), day,
                        now-timedelta(days=1), day-timedelta(days=20), day))
        cursor.execute("""INSERT INTO residency_history
          (entity_type,entity_id,solar_system_id,valid_from,valid_to,status,confidence,
           summary_evidence,config_version,ruleset_id,last_observed_at)
          VALUES ('character',90009992,31009991,%s,NULL,'current_resident',0.8,'{}','character-history-v1','legacy',%s),
                 ('character',90009992,31009992,%s,NULL,'current_resident',0.8,'{}','character-history-v1','legacy',%s),
                 ('character',90009992,31009993,%s,%s,'likely_moved_out',0.6,'{}','character-history-v1','legacy',%s)""",
                       (now-timedelta(days=20), now, now-timedelta(days=20), now,
                        now-timedelta(days=20), now-timedelta(days=1), now-timedelta(days=1)))
    monkeypatch.setattr(characters, "connect_database", lambda: psycopg2.connect(url))
    response = TestClient(app).get("/api/v1/characters/90009992")
    assert response.status_code == 200
    report = response.json()
    assert [row["j_name"] for row in report["current_resident_systems"]] == ["J900001"]
    assert [row["j_name"] for row in report["past_resident_systems"]] == ["J900003"]
    assert {row["j_name"] for row in report["activity_timeline"]["systems"]} == {"J900001", "J900003"}
    assert all(not row["structure_loss_days"] for row in report["activity_timeline"]["systems"])


@pytest.mark.integration
def test_character_rankings_and_recent_feed_use_distinct_direct_killmails(character_database_url, monkeypatch):
    url = character_database_url
    now = datetime.now(UTC).replace(microsecond=0)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (now.date(),))
        cursor.execute("""INSERT INTO wormhole_systems
          (solar_system_id,j_name,region_id,can_anchor_structures,residency_inference_allowed,
           source_name,source_version,source_url)
          VALUES (31009994,'J900004',11000001,true,true,'test','test','test')""")
        cursor.execute("INSERT INTO characters(character_id,name) VALUES (90009994,'Combat Pilot')")
        cursor.execute("""INSERT INTO characters(character_id,name)
          VALUES (90009997,'Shared Pilot'),(90009998,'Occasional Pilot')""")
        cursor.execute("""INSERT INTO corporations(corporation_id,name,is_npc)
          VALUES (29999991,'Own Corp',false),(29999992,'Shared Corp',false)""")
        cursor.execute("""INSERT INTO eve_type_classifications
          (type_id,group_id,category_id,type_name,group_name,is_home_utility_signal,
           is_pod,is_ratting_ship,source_version)
          VALUES (9001,25,6,'Test Ship','Frigate',false,false,false,'test'),
                 (9002,25,6,'Lost Ship','Frigate',false,false,false,'test'),
                 (9003,29,6,'Capsule','Capsule',false,true,false,'test')""")
        for index in range(11):
            occurred = now - timedelta(minutes=index + 2)
            killmail_id = 99009900 + index
            cursor.execute("""INSERT INTO killmails
              (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
               payload_hash,normalized_version)
              VALUES (%s,%s,31009994,'test','test','test','test')""", (killmail_id, occurred))
            role = "victim" if index == 10 else "attacker"
            ship = 9002 if index == 10 else 9001
            cursor.execute("""INSERT INTO killmail_participants
              (killmail_id,occurred_at,participant_index,role,character_id,corporation_id,ship_type_id)
              VALUES (%s,%s,0,%s,90009994,29999991,%s)""", (killmail_id, occurred, role, ship))
            if index < 10:
                cursor.execute("""INSERT INTO killmail_participants
                  (killmail_id,occurred_at,participant_index,role,character_id,corporation_id,ship_type_id)
                  VALUES (%s,%s,1,'attacker',90009997,29999992,9003),
                         (%s,%s,2,'attacker',90009997,29999992,9003)""",
                               (killmail_id, occurred, killmail_id, occurred))
                if index == 0:
                    cursor.execute("""INSERT INTO killmail_participants
                      (killmail_id,occurred_at,participant_index,role,character_id,corporation_id,ship_type_id)
                      VALUES (%s,%s,3,'attacker',90009998,29999992,9003)""",
                                   (killmail_id, occurred))
    monkeypatch.setattr(characters, "connect_database", lambda: psycopg2.connect(url))
    report = TestClient(app).get("/api/v1/characters/90009994").json()
    ships = report["activity_profile"]["top_ships"]
    assert [(ship["ship_type_id"], ship["killmail_count"]) for ship in ships] == [(9001, 10), (9002, 1)]
    assert report["activity_profile"]["friends"][0]["shared_killmail_count"] == 10
    assert report["activity_profile"]["friends"][0]["character_id"] == 90009997
    assert report["activity_profile"]["friends"][0]["name"] == "Shared Pilot"
    assert len(report["activity_profile"]["friends"]) == 1
    assert report["recent_activity_total"] == 11
    assert sum(1 for killmail in report["recent_activity"] if killmail["is_loss"]) == 1
    assert next(killmail for killmail in report["recent_activity"] if killmail["is_loss"])["victim_corporation_id"] == 29999991


@pytest.mark.integration
def test_public_profile_ceo_and_esi_employment_are_separate_from_combat(character_database_url, monkeypatch):
    url = character_database_url
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("INSERT INTO corporations(corporation_id,name,is_npc) VALUES (29999993,'Current Corp',false)")
        cursor.execute("INSERT INTO alliances(alliance_id,name) VALUES (99009993,'Current Alliance')")
    class Client:
        def get_public_character(self, character_id, *, history=False):
            assert character_id == 90009995
            payload = ([{"corporation_id": 29999993, "record_id": 2,
                         "start_date": "2026-07-01T00:00:00Z"},
                        {"corporation_id": 29999991, "record_id": 1,
                         "start_date": "2025-07-01T00:00:00Z"}]
                       if history else {"name": "No Combat Pilot", "corporation_id": 29999993,
                                        "alliance_id": 99009993, "birthday": "2020-01-01T00:00:00Z"})
            return TransportResponse(200, {}, payload)
    monkeypatch.setattr(characters, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(characters, "esi_client", Client())
    monkeypatch.setattr(characters, "load_public_profile", lambda connection, corporation_id, client:
                        {"name": "Current Corp", "ceo_id": 90009995, "status": "fresh"})
    monkeypatch.setattr(characters, "public_history_cutoff", lambda connection: datetime(2026, 1, 1).date())
    characters._identity_cache.clear()
    client = TestClient(app)
    profile = client.get("/api/v1/characters/90009995/profile").json()
    assert profile["name"] == "No Combat Pilot"
    assert profile["is_ceo"] is True
    assert profile["alliance_name"] == "Current Alliance"
    employment = client.get("/api/v1/characters/90009995/employment-history").json()
    assert employment["source"] == "CCP ESI corporation history"
    assert employment["entries"][1]["valid_from"] == "2026-01-01T00:00:00Z"
    assert employment["entries"][1]["window_limited"] is True
    assert client.get("/api/v1/characters/90009995").json()["current_resident_systems"] == []


def test_unknown_public_character_id_returns_404(monkeypatch):
    class MissingClient:
        def get_public_character(self, character_id, *, history=False):
            raise EsiResponseError(404)
    monkeypatch.setattr(characters, "esi_client", MissingClient())
    characters._identity_cache.clear()
    assert TestClient(app).get("/api/v1/characters/90009996/profile").status_code == 404
