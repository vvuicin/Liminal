import os
from datetime import date

import psycopg2
import pytest

from app.activity.aggregates import aggregate_day
from app.importers.everef import ingest, normalize


@pytest.mark.integration
def test_daily_aggregates_are_idempotent_exact_and_exclude_npc_corps() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    day = date(2026, 11, 12)
    payloads = [
        {
            "killmail_id": 860001,
            "killmail_hash": "utility-loss",
            "killmail_time": "2026-11-12T01:00:00Z",
            "solar_system_id": 31000005,
            "victim": {
                "character_id": 2110000001,
                "corporation_id": 2000001,
                "ship_type_id": 100,
            },
            "attackers": [
                {
                    "character_id": 2110000002,
                    "corporation_id": 2000002,
                    "ship_type_id": 101,
                    "final_blow": True,
                }
            ],
        },
        {
            "killmail_id": 860002,
            "killmail_hash": "resident-kill",
            "killmail_time": "2026-11-12T02:00:00Z",
            "solar_system_id": 31000005,
            "victim": {
                "character_id": 2110000003,
                "corporation_id": 1000001,
                "ship_type_id": 101,
            },
            "attackers": [
                {
                    "character_id": 2110000004,
                    "corporation_id": 2000001,
                    "ship_type_id": 101,
                    "final_blow": True,
                }
            ],
        },
        {
            "killmail_id": 860003,
            "killmail_hash": "structure-loss",
            "killmail_time": "2026-11-12T03:00:00Z",
            "solar_system_id": 31000005,
            "victim": {
                "corporation_id": 2000003,
                "alliance_id": 99000001,
                "ship_type_id": 102,
            },
            "attackers": [
                {
                    "character_id": 2110000002,
                    "corporation_id": 2000002,
                    "ship_type_id": 101,
                    "final_blow": True,
                }
            ],
        },
        {
            "killmail_id": 860004,
            "killmail_hash": "co-defender-loss",
            "killmail_time": "2026-11-12T04:00:00Z",
            "solar_system_id": 31000005,
            "victim": {
                "character_id": 2110000005,
                "corporation_id": 2000004,
                "ship_type_id": 101,
            },
            "attackers": [
                {
                    "character_id": 2110000002,
                    "corporation_id": 2000002,
                    "ship_type_id": 101,
                    "final_blow": True,
                }
            ],
        },
    ]
    events = [normalize(payload, {31000005}) for payload in payloads]
    assert all(event is not None for event in events)

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
            (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
             residency_inference_allowed,source_name,source_version,source_url)
            VALUES (31000005,'Thera',11000001,false,true,true,'test','test','test')
            ON CONFLICT(solar_system_id) DO NOTHING"""
        )
        cursor.execute(
            """INSERT INTO eve_type_classifications
            (type_id,group_id,category_id,type_name,group_name,is_home_utility_signal,
             is_pod,is_ratting_ship,structure_tier,source_version)
            VALUES
              (100,28,6,'Epithal','Hauler',true,false,false,NULL,'test'),
              (101,25,6,'Rifter','Frigate',false,false,false,NULL,'test'),
              (102,1657,65,'Astrahus','Citadel',false,false,false,'high_residency','test')
            ON CONFLICT(type_id) DO NOTHING"""
        )
        connection.commit()
        ingest(connection, events, "fixture", source_name="everef")

        first = aggregate_day(connection, day)
        cursor.execute(
            "SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='daily_aggregates'",
            (day,),
        )
        first_revision = cursor.fetchone()[0]
        second = aggregate_day(connection, day)
        cursor.execute(
            "SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='daily_aggregates'",
            (day,),
        )
        assert cursor.fetchone()[0] > first_revision
        assert first.character_rows == second.character_rows == 5
        assert first.corporation_rows == second.corporation_rows == 4

        cursor.execute(
            """SELECT kills,losses,utility_losses,encounters,active_pilot_ids
               FROM corp_system_daily
               WHERE corporation_id=2000001 AND solar_system_id=31000005 AND day=%s""",
            (day,),
        )
        assert cursor.fetchone() == (1, 1, 1, 2, [2110000001, 2110000004])
        cursor.execute("SELECT count(*) FROM corp_system_daily WHERE corporation_id < 2000000")
        assert cursor.fetchone()[0] == 0
        cursor.execute(
            """SELECT corporation_id,losses FROM character_system_daily
               WHERE character_id=2110000003 AND day=%s""",
            (day,),
        )
        assert cursor.fetchone() == (1000001, 1)
        cursor.execute(
            """SELECT owner_corporation_id,structure_tier,co_defender_corp_ids,
                      attacker_summary->'corporation_ids'
               FROM structure_loss_events WHERE killmail_id=860003"""
        )
        owner, tier, co_defenders, attackers = cursor.fetchone()
        assert (owner, tier, co_defenders, attackers) == (
            2000003,
            "high_residency",
            [2000001, 2000004],
            [2000002],
        )
        cursor.execute(
            """SELECT everef_imported FROM data_coverage_daily
               WHERE solar_system_id=31000005 AND day=%s""",
            (day,),
        )
        assert cursor.fetchone()[0] is False  # An event is not a reconciled daily archive.

        cursor.execute(
            "UPDATE eve_type_classifications SET structure_tier=NULL WHERE type_id=102"
        )
        aggregate_day(connection, day)
        cursor.execute(
            "SELECT count(*) FROM structure_loss_events WHERE killmail_id=860003"
        )
        assert cursor.fetchone()[0] == 0
        cursor.execute(
            "UPDATE eve_type_classifications SET structure_tier='high_residency' WHERE type_id=102"
        )

        cursor.execute("DELETE FROM character_system_daily WHERE day=%s", (day,))
        cursor.execute("DELETE FROM corp_system_daily WHERE day=%s", (day,))
        cursor.execute("DELETE FROM data_coverage_daily WHERE day=%s", (day,))
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=860003")
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 860001 AND 860004")
        cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 860001 AND 860004")
        cursor.execute(
            "DELETE FROM characters WHERE character_id BETWEEN 2110000001 AND 2110000005"
        )
        cursor.execute(
            "DELETE FROM corporations WHERE corporation_id IN (1000001,2000001,2000002,2000003,2000004)"
        )
        cursor.execute("DELETE FROM alliances WHERE alliance_id=99000001")
