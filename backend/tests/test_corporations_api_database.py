"""Corporation selection and reverse residency use real migrated PostgreSQL."""

import json
import os
from datetime import UTC, datetime, timedelta

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.main import app


def test_npc_corporation_id_is_absent_from_search_results() -> None:
    response = TestClient(app).get("/api/v1/corporations/search", params={"q": "1000175"})
    assert response.status_code == 200
    assert response.json()["matches"] == []


@pytest.mark.integration
def test_local_search_disambiguates_similar_names_and_cached_ticker(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    now = datetime(2026, 11, 17, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO corporations(corporation_id,name,is_npc,resolution_status)
               VALUES (29991001,'Quiet Holders',false,'resolved'),
                      (29991002,'Quiet Hunters',false,'resolved')"""
        )
        cursor.execute(
            """INSERT INTO corporation_public_profiles
               (corporation_id,ticker,fetched_at,expires_at)
               VALUES (29991001,'QHLD',%s,%s)""",
            (now, now + timedelta(hours=1)),
        )
        connection.commit()
    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    try:
        by_name = TestClient(app).get("/api/v1/corporations/search", params={"q": "Quiet"})
        assert by_name.status_code == 200
        assert [row["corporation_id"] for row in by_name.json()["matches"]] == [29991001, 29991002]
        by_ticker = TestClient(app).get("/api/v1/corporations/search", params={"q": "QHLD"})
        assert by_ticker.status_code == 200
        assert [row["corporation_id"] for row in by_ticker.json()["matches"]] == [29991001]
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM corporation_public_profiles WHERE corporation_id=29991001")
            cursor.execute("DELETE FROM corporations WHERE corporation_id IN (29991001,29991002)")


@pytest.mark.integration
def test_exact_public_name_fallback_does_not_claim_partial_discovery(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    class Client:
        def resolve_ids(self, names):
            assert names == ["Unseen Holding Corp"]
            return {"corporations": [{"id": 29991003, "name": "Unseen Holding Corp"}]}

    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(routes, "esi_client", Client())
    response = TestClient(app).get("/api/v1/corporations/search", params={"q": "Unseen Holding Corp"})
    assert response.status_code == 200
    assert response.json()["lookup_status"] == "exact_public"
    assert response.json()["matches"] == [{
        "corporation_id": 29991003, "name": "Unseen Holding Corp",
        "ticker": None, "source": "exact_public",
    }]


@pytest.mark.integration
def test_exact_public_name_is_found_alongside_similar_local_names(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    class Client:
        def resolve_ids(self, names):
            assert names == ["Quiet Holders"]
            return {"corporations": [{"id": 29991005, "name": "Quiet Holders"}]}

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("""INSERT INTO corporations(corporation_id,name,is_npc,resolution_status)
                          VALUES (29991006,'Quiet Holders Annex',false,'resolved')""")
        connection.commit()
    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(routes, "esi_client", Client())
    try:
        response = TestClient(app).get("/api/v1/corporations/search", params={"q": "Quiet Holders"})
        assert response.status_code == 200
        assert [row["corporation_id"] for row in response.json()["matches"]] == [29991005, 29991006]
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM corporations WHERE corporation_id=29991006")


@pytest.mark.integration
def test_numeric_id_selection_does_not_require_combat(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    response = TestClient(app).get("/api/v1/corporations/search", params={"q": "29991004"})
    assert response.status_code == 200
    assert response.json()["matches"] == [{
        "corporation_id": 29991004, "name": None,
        "ticker": None, "source": "id",
    }]


def test_npc_corporation_profile_is_rejected() -> None:
    response = TestClient(app).get("/api/v1/corporations/1000001/profile")
    assert response.status_code == 422


@pytest.mark.integration
@pytest.mark.parametrize("algorithm", ["corp-residency-v16", "corp-residency-v17", "corp-residency-v18", "corp-residency-v19"])
def test_reverse_report_matches_system_conclusions_for_multiple_homes_and_history(monkeypatch, algorithm) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes
    from app.api.routes import systems

    corporation_id = 29992001
    ruleset = "corporation-search-test"
    systems_by_name = {
        "J998001": 31009801, "J998002": 31009802, "J998003": 31009803,
        "J998004": 31009804, "J998005": 31009805,
        "J998006": 31009806, "J998007": 31009807,
    }
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        previous_ruleset = cursor.fetchone()[0]
        try:
            cursor.execute(
                """INSERT INTO corporations(corporation_id,name,is_npc,resolution_status)
                   VALUES (%s,'Many Homes',false,'resolved')""",
                (corporation_id,),
            )
            for name, system_id in systems_by_name.items():
                cursor.execute(
                    """INSERT INTO wormhole_systems
                       (solar_system_id,j_name,region_id,residency_inference_allowed,
                        can_anchor_structures,has_npc_stations,source_name,source_version,source_url)
                       VALUES (%s,%s,11000001,true,true,false,'test','test','test')""",
                    (system_id, name),
                )
            for index, disposition in ((1, "resident_candidate"), (2, "resident_candidate"),
                                       (3, "potential_resident"), (4, "visitor")):
                evidence = {
                    "algorithm": algorithm,
                    "observed_activity": {"active_days": 0, "active_weeks": 0,
                                          "unique_pilots": 0, "local_losses": 0},
                    "observation_limitations": {"coverage_ratio": 1,
                                                "coverage_below_recommended": False,
                                                "absence_is_not_evidence_of_absence": True},
                    "persistence": {"last_active_day": None, "days_since_last_active": None},
                    "eviction_assessment": {"status": "possible_eviction" if index == 2 else None},
                }
                cursor.execute(
                    """INSERT INTO corp_residency_scores
                       (corporation_id,solar_system_id,config_version,score,confidence,
                        system_concentration_ratio,feature_breakdown,computed_at,ruleset_id)
                       VALUES (%s,%s,%s,80,.8,0,%s::jsonb,%s,%s)""",
                    (corporation_id, systems_by_name[f"J99800{index}"], algorithm,
                     json.dumps({"disposition": disposition, "as_of": "2026-11-16", "evidence": evidence}),
                     datetime(2026, 11, 16, 12, tzinfo=UTC), ruleset),
                )
            cursor.execute(
                """INSERT INTO corp_residency_scores
                   (corporation_id,solar_system_id,config_version,score,confidence,
                    system_concentration_ratio,feature_breakdown,computed_at,ruleset_id)
                   VALUES (%s,%s,'corp-residency-v11',20,.2,0,%s::jsonb,%s,%s)""",
                (corporation_id, systems_by_name["J998006"],
                 json.dumps({"disposition": "potential_resident", "evidence": {
                     "algorithm": "corp-residency-v11", "observed_activity": {"active_days": 0}}}),
                 datetime(2026, 11, 16, 12, tzinfo=UTC), ruleset),
            )
            for system_name, start, end, status in (
                ("J998001", "2026-01-01", "2026-03-01", "likely_moved_out"),
                ("J998001", "2026-04-01", None, "current_resident"),
                ("J998004", "2026-02-01", "2026-05-01", "likely_evicted"),
                ("J998006", "2026-02-01", "2026-05-01", "likely_evicted"),
            ):
                cursor.execute(
                    """INSERT INTO residency_history
                       (entity_type,entity_id,solar_system_id,valid_from,valid_to,status,
                        confidence,summary_evidence,config_version,ruleset_id)
                       VALUES ('corporation',%s,%s,%s,%s,%s,.7,'{}'::jsonb,
                               %s,%s)""",
                    (corporation_id, systems_by_name[system_name], start, end, status, algorithm, ruleset),
                )
            cursor.execute(
                """INSERT INTO structure_loss_events
                   (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                    structure_type_id,structure_tier)
                   VALUES (9998005,'2026-07-01',%s,%s,35835,'high_residency')""",
                (systems_by_name["J998005"], corporation_id),
            )
            cursor.execute(
                """INSERT INTO structure_loss_events
                   (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                    structure_type_id,structure_tier)
                   VALUES (9998002,'2026-11-15',%s,%s,35835,'high_residency')""",
                (systems_by_name["J998002"], corporation_id),
            )
            cursor.execute(
                """INSERT INTO corp_system_daily(corporation_id,solar_system_id,day)
                   VALUES (%s,%s,'2026-11-14'),(%s,%s,'2026-11-16'),
                          (%s,%s,'2026-11-14'),(%s,%s,'2026-11-15')""",
                (corporation_id, systems_by_name["J998001"],
                 corporation_id, systems_by_name["J998002"],
                 corporation_id, systems_by_name["J998003"],
                 corporation_id, systems_by_name["J998007"]),
            )
            # A holding owner's loss must appear on each supported resident's timeline
            # without relying on any eviction event or primary-corporation slot.
            cursor.execute("""INSERT INTO structure_loss_events
              (killmail_id,occurred_at,solar_system_id,owner_corporation_id,structure_type_id,structure_tier)
              VALUES (9998001,'2026-11-13',%s,29992999,35835,'high_residency')""",
              (systems_by_name["J998001"],))
            cursor.execute("""INSERT INTO structure_loss_correlations
              (killmail_id,affected_corporation_id,correlation_kind,eligible_for_assessment,rationale,computed_at,ruleset_id)
              VALUES(9998001,29992999,'direct_resident_owner',true,%s::jsonb,now(),%s)""",
              (json.dumps({"affected_corporation_ids":[corporation_id,29992999]}),ruleset))
            cursor.execute("UPDATE active_history_ruleset SET ruleset_id=%s WHERE singleton=true", (ruleset,))
            connection.commit()
            monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
            monkeypatch.setattr(systems, "connect_database", lambda: psycopg2.connect(url))

            response = TestClient(app).get(f"/api/v1/corporations/{corporation_id}")
            assert response.status_code == 200
            report = response.json()
            assert report["ruleset_id"] == ruleset
            assert {entry["j_name"] for entry in report["current_resident_systems"]} == {"J998001", "J998002"}
            assert [entry["j_name"] for entry in report["potential_resident_systems"]] == ["J998003"]
            assert [(entry["j_name"], entry["status"]) for entry in report["past_resident_systems"]] == [
                ("J998004", "likely_evicted")]
            assert [entry["j_name"] for entry in report["possible_past_resident_systems"]] == ["J998005"]
            timeline = report["activity_timeline"]
            timeline_by_system = {entry["j_name"]: entry for entry in timeline["systems"]}
            assert {name: entry["status"] for name, entry in timeline_by_system.items()} == {
                "J998001": "resident_candidate", "J998002": "resident_candidate",
                "J998003": "potential_resident", "J998004": "likely_evicted",
                "J998005": "possible_past_resident",
            }
            assert timeline_by_system["J998001"]["active_days"] == ["2026-11-14"]
            assert timeline_by_system["J998001"]["structure_loss_days"] == []
            assert timeline_by_system["J998001"]["owned_structure_loss_days"] == []
            assert timeline_by_system["J998002"]["active_days"] == ["2026-11-16"]
            assert timeline_by_system["J998002"]["structure_loss_days"] == ["2026-11-15"]
            assert timeline_by_system["J998002"]["owned_structure_loss_days"] == ["2026-11-15"]
            assert timeline_by_system["J998003"]["active_days"] == ["2026-11-14"]
            assert timeline_by_system["J998004"]["active_days"] == []
            assert timeline_by_system["J998005"]["structure_loss_days"] == ["2026-07-01"]
            assert "J998007" not in timeline_by_system
            assert [entry["status"] for entry in report["history"] if entry["j_name"] == "J998001"] == [
                "current_resident", "likely_moved_out"]
            for system_name in ("J998001", "J998002", "J998003"):
                system_report = TestClient(app).get(f"/api/v1/systems/{system_name}").json()
                if system_name == "J998001":
                    local = next(row for row in system_report["activity_timeline"]["corporations"] if row["corporation_id"] == corporation_id)
                    assert local["structure_loss_days"] == []
                    assert local["owned_structure_loss_days"] == []
                group = "potential_residents" if system_name == "J998003" else "current_likely_residents"
                published = next(item for item in system_report[group] if item["corporation_id"] == corporation_id)
                reverse_group = "potential_resident_systems" if system_name == "J998003" else "current_resident_systems"
                reverse = next(item for item in report[reverse_group] if item["j_name"] == system_name)
                for field in ("score", "confidence", "disposition", "residency_evidence"):
                    assert reverse[field] == published[field]
            assert not any(entry["j_name"] == "J998001" for entry in report["past_resident_systems"])
            assert not any(entry["j_name"] == "J998004" for entry in report["current_resident_systems"])
            assert not any(entry["j_name"] == "J998006" for entry in report["past_resident_systems"])
            cursor.execute("DELETE FROM corp_residency_scores WHERE ruleset_id=%s", (ruleset,))
            connection.commit()
            former_only = TestClient(app).get(f"/api/v1/corporations/{corporation_id}").json()
            assert former_only["current_resident_systems"] == []
            assert {entry["j_name"] for entry in former_only["activity_timeline"]["systems"]} == {
                "J998002", "J998004", "J998005", "J998006",
            }
        finally:
            connection.rollback()
            cursor.execute("UPDATE active_history_ruleset SET ruleset_id=%s WHERE singleton=true", (previous_ruleset,))
            cursor.execute("DELETE FROM corp_residency_scores WHERE ruleset_id=%s", (ruleset,))
            cursor.execute("DELETE FROM residency_history WHERE ruleset_id=%s", (ruleset,))
            cursor.execute("DELETE FROM corp_system_daily WHERE corporation_id=%s", (corporation_id,))
            cursor.execute("DELETE FROM structure_loss_correlations WHERE ruleset_id=%s", (ruleset,))
            cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id IN (9998001,9998002,9998005)")
            cursor.execute("DELETE FROM corporations WHERE corporation_id=%s", (corporation_id,))
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id = ANY(%s)", (list(systems_by_name.values()),))
            connection.commit()


@pytest.mark.integration
def test_unobserved_corporation_has_empty_local_residency_report(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    response = TestClient(app).get("/api/v1/corporations/29999999")
    assert response.status_code == 200
    report = response.json()
    assert report["current_resident_systems"] == []
    assert report["potential_resident_systems"] == []
    assert report["past_resident_systems"] == []
    assert report["history"] == []


@pytest.mark.integration
def test_corporation_feeds_include_all_recent_participation_and_only_owned_home_losses(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    corporation_id, other_id = 29998801, 29998802
    first_system_id, second_system_id = 31009881, 31009882
    now = datetime.now(UTC)
    recent_victim = now - timedelta(hours=2)
    recent_attacker = now - timedelta(hours=1)
    old_victim = now - timedelta(hours=25)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (now.date(),))
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (old_victim.date(),))
        cursor.execute("""INSERT INTO wormhole_systems
          (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
           residency_inference_allowed,source_name,source_version,source_url)
          VALUES (%s,'J988801',11000001,true,false,true,'test','test','test'),
                 (%s,'J988802',11000001,true,false,true,'test','test','test')""",
          (first_system_id, second_system_id))
        cursor.execute("""INSERT INTO corporations(corporation_id,name,is_npc,resolution_status)
          VALUES (%s,'Feed Owner',false,'resolved'),(%s,'Other Owner',false,'resolved')""",
          (corporation_id, other_id))
        for killmail_id, occurred_at, system_id in (
            (9988801, recent_victim, first_system_id),
            (9988802, recent_attacker, second_system_id),
            (9988803, old_victim, first_system_id),
        ):
            cursor.execute("""INSERT INTO killmails
              (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
               payload_hash,normalized_version)
              VALUES (%s,%s,%s,'test','test','test','test')""",
              (killmail_id, occurred_at, system_id))
        cursor.execute("""INSERT INTO killmail_participants
          (killmail_id,occurred_at,participant_index,role,corporation_id,ship_type_id)
          VALUES (9988801,%s,0,'victim',%s,35835),
                 (9988801,%s,1,'final_blow',%s,587),
                 (9988802,%s,0,'victim',%s,587),
                 (9988802,%s,1,'final_blow',%s,29984),
                 (9988803,%s,0,'victim',%s,35835)""",
          (recent_victim, corporation_id, recent_victim, other_id,
           recent_attacker, other_id, recent_attacker, corporation_id,
           old_victim, corporation_id))
        cursor.execute("""INSERT INTO structure_loss_events
          (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
           structure_type_id,structure_tier)
          VALUES (9988801,%s,%s,%s,35835,'high_residency'),
                 (9988802,%s,%s,%s,35835,'high_residency'),
                 (9988804,%s,%s,%s,2233,'low_poco_pos')""",
          (recent_victim, first_system_id, corporation_id,
           recent_attacker, second_system_id, other_id,
           recent_victim, first_system_id, corporation_id))
        connection.commit()
    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    try:
        client = TestClient(app)
        response = client.get(f"/api/v1/corporations/{corporation_id}")
        assert response.status_code == 200
        report = response.json()
        assert report["recent_activity_total"] == 2
        assert [(item["killmail_id"], item["system_name"]) for item in report["recent_activity"]] == [
            (9988802, "J988802"), (9988801, "J988801"),
        ]
        assert report["recent_activity"][0]["victim_corporation_id"] == other_id
        assert report["recent_activity"][0]["final_blow_corporation_id"] == corporation_id
        assert [item["killmail_id"] for item in report["observed_facts"]["structure_losses"]] == [9988801]
        assert report["observed_facts"]["structure_losses"][0]["system_name"] == "J988801"
        assert report["observed_facts"]["structure_losses"][0]["victim_corporation_id"] == corporation_id
        feed = client.get(f"/api/v1/corporations/{corporation_id}/recent-activity")
        assert feed.status_code == 200
        assert feed.headers["cache-control"] == "no-store"
        assert [item["killmail_id"] for item in feed.json()["recent_activity"]] == [9988802, 9988801]
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id IN (9988801,9988802,9988804)")
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id IN (9988801,9988802,9988803)")
            cursor.execute("DELETE FROM killmails WHERE killmail_id IN (9988801,9988802,9988803)")
            cursor.execute("DELETE FROM corporations WHERE corporation_id IN (%s,%s)", (corporation_id, other_id))
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id IN (%s,%s)", (first_system_id, second_system_id))


@pytest.mark.integration
def test_friends_require_ten_distinct_shared_attacker_killmails_in_90_days(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    from app.api.routes import corporations as routes

    observed = datetime(2026, 11, 18, 12, tzinfo=UTC)
    corporation_id, first_friend, second_friend = 29997001, 29997002, 29997003
    victim_id, old_friend, npc_id = 29997004, 29997005, 1009701
    system_id = 31009701

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return observed

    events = [
        (9970001, observed - timedelta(days=1), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
            ("attacker", corporation_id, None), ("final_blow", first_friend, None),
            ("attacker", first_friend, None), ("attacker", npc_id, None),
        ]),
        (9970002, observed - timedelta(days=2), [
            ("victim", victim_id, None), ("final_blow", corporation_id, None),
            ("attacker", victim_id, first_friend),
        ]),
        (9970003, observed - timedelta(days=3), [
            ("victim", victim_id, None), ("attacker", victim_id, corporation_id),
            ("attacker", second_friend, None),
        ]),
        (9970004, observed - timedelta(days=4), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
            ("final_blow", second_friend, None),
        ]),
        (9970005, observed - timedelta(days=90), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
            ("attacker", old_friend, None),
        ]),
        (9970006, observed - timedelta(days=90, seconds=1), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
            ("attacker", old_friend, None),
        ]),
        (9970007, observed - timedelta(hours=1), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
        ]),
    ]
    events.extend(
        (9970008 + index, observed - timedelta(days=5 + index), [
            ("victim", victim_id, None), ("attacker", corporation_id, None),
            ("attacker", first_friend if index < 8 else second_friend, None),
        ]) for index in range(15)
    )
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        for _, occurred_at, _ in events:
            cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)",
                           (occurred_at.date().replace(day=1),))
        cursor.execute("""INSERT INTO wormhole_systems
          (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
           residency_inference_allowed,source_name,source_version,source_url)
          VALUES (%s,'J997001',11000001,true,false,true,'test','test','test')""", (system_id,))
        cursor.execute("INSERT INTO alliances(alliance_id,name) VALUES (29997000,'Test Alliance')")
        cursor.executemany("""INSERT INTO corporations
          (corporation_id,name,alliance_id,is_npc,resolution_status)
          VALUES (%s,%s,%s,%s,'resolved')""", [
            (corporation_id, "Viewed Corp", 29997000, False),
            (first_friend, "First Friend", 29997000, False),
            (second_friend, "Second Friend", None, False),
            (victim_id, "Victim Corp", None, False),
            (old_friend, "Boundary Friend", None, False),
            (npc_id, "NPC Corp", None, True),
        ])
        for killmail_id, occurred_at, participants in events:
            cursor.execute("""INSERT INTO killmails
              (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
               payload_hash,normalized_version)
              VALUES (%s,%s,%s,'test','test','test','test')""",
              (killmail_id, occurred_at, system_id))
            cursor.executemany("""INSERT INTO killmail_participants
              (killmail_id,occurred_at,participant_index,role,corporation_id,event_corporation_id)
              VALUES (%s,%s,%s,%s,%s,%s)""", [
                (killmail_id, occurred_at, index, role, corp_id,
                 event_corp_id if event_corp_id is not None else corp_id)
                for index, (role, corp_id, event_corp_id) in enumerate(participants)
            ])
        connection.commit()
    monkeypatch.setattr(routes, "connect_database", lambda: psycopg2.connect(url))
    monkeypatch.setattr(routes, "datetime", FrozenDatetime)
    try:
        response = TestClient(app).get(f"/api/v1/corporations/{corporation_id}")
        assert response.status_code == 200
        friends = response.json()["activity_profile"]["friends"]
        assert [(item["corporation_id"], item["name"], item["shared_killmail_count"])
                for item in friends] == [
            (first_friend, "First Friend", 10),
        ]
        assert friends[0]["last_shared_at"] == "2026-11-17T12:00:00Z"
    finally:
        with psycopg2.connect(url) as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 9970001 AND 9970022")
            cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 9970001 AND 9970022")
            cursor.execute("DELETE FROM corporations WHERE corporation_id IN %s",
                           ((corporation_id, first_friend, second_friend, victim_id, old_friend, npc_id),))
            cursor.execute("DELETE FROM alliances WHERE alliance_id=29997000")
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
