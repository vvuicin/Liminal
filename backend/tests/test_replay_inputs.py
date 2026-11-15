"""Replay change tracking and archive coverage against PostgreSQL."""
from __future__ import annotations

import os
from datetime import date

import psycopg2
import pytest

from app.importers.everef import ingest, normalize
from app.importers.r2z2 import mark_archive_completed
from app.importers.sde_types import TypeClassification, upsert_type_classifications


@pytest.mark.integration
def test_new_combat_changes_day_revision_but_duplicate_does_not() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    day = date(2026, 9, 19)
    system_id = 31009989
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J989A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        connection.commit()
        def event(killmail_id: int):
            return normalize({
                "killmail_id": killmail_id,
                "killmail_hash": str(killmail_id),
                "killmail_time": "2026-09-19T01:00:00Z",
                "solar_system_id": system_id,
                "victim": {"corporation_id": 2000001, "ship_type_id": 1},
                "attackers": [],
            }, {system_id})

        ingest(connection, [event(899001)], "live", source_name="r2z2")
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='combat'", (day,))
        first = cursor.fetchone()[0]
        ingest(connection, [event(899001)], "live", source_name="r2z2")
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='combat'", (day,))
        assert cursor.fetchone()[0] == first
        ingest(connection, [event(899002)], "live", source_name="r2z2")
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='combat'", (day,))
        assert cursor.fetchone()[0] > first
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id IN (899001,899002)")
        cursor.execute("DELETE FROM killmails WHERE killmail_id IN (899001,899002)")
        cursor.execute("DELETE FROM source_fact_revisions WHERE day=%s", (day,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))


@pytest.mark.integration
def test_completed_empty_archive_is_covered_and_changes_source_revision() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    day = date(2026, 9, 20)
    system_id = 31009988
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J988A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        connection.commit()
        mark_archive_completed(connection, day, "test:empty")
        cursor.execute(
            """SELECT everef_imported FROM data_coverage_daily
               WHERE solar_system_id=%s AND day=%s""", (system_id, day),
        )
        assert cursor.fetchone() == (True,)
        cursor.execute("SELECT count(*) FROM killmails WHERE solar_system_id=%s AND occurred_at::date=%s", (system_id, day))
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT count(*) FROM data_coverage_daily WHERE solar_system_id=%s AND day=%s", (system_id, date(2026, 9, 21)))
        assert cursor.fetchone()[0] == 0
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='everef_archive'", (day,))
        first = cursor.fetchone()[0]
        mark_archive_completed(connection, day, "test:empty")
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='everef_archive'", (day,))
        assert cursor.fetchone()[0] == first
        cursor.execute("DELETE FROM data_coverage_daily WHERE day=%s", (day,))
        cursor.execute("DELETE FROM archive_import_runs WHERE day=%s", (day,))
        cursor.execute("DELETE FROM source_fact_revisions WHERE day=%s", (day,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))


@pytest.mark.integration
def test_reclassifying_a_used_ship_marks_its_combat_day_dirty() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    day = date(2026, 9, 21)
    system_id = 31009987
    type_id = 987654
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J987A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        connection.commit()
        before = TypeClassification(type_id, 1, 6, "Fixture Ship", "Fixture Group", False, False, False, None)
        after = TypeClassification(type_id, 1, 6, "Fixture Ship", "Fixture Group", True, False, False, None)
        upsert_type_classifications(connection, iter([before]), source_version="fixture-1")
        event = normalize({
            "killmail_id": 899003,
            "killmail_hash": "899003",
            "killmail_time": "2026-09-21T01:00:00Z",
            "solar_system_id": system_id,
            "victim": {"corporation_id": 2000001, "ship_type_id": type_id},
            "attackers": [],
        }, {system_id})
        ingest(connection, [event], "live", source_name="r2z2")
        upsert_type_classifications(connection, iter([after]), source_version="fixture-2")
        cursor.execute("SELECT revision FROM source_fact_revisions WHERE day=%s AND kind='classification'", (day,))
        assert cursor.fetchone() is not None
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id=899003")
        cursor.execute("DELETE FROM killmails WHERE killmail_id=899003")
        cursor.execute("DELETE FROM source_fact_revisions WHERE day=%s", (day,))
        cursor.execute("DELETE FROM eve_type_classifications WHERE type_id=%s", (type_id,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
