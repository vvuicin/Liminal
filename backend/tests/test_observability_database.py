import os
from datetime import UTC, datetime

import psycopg2
import pytest

from app.importers.everef import ingest, normalize
from app.observability.metrics import collect_operational_metrics


@pytest.mark.integration
def test_overlap_updates_dedup_and_operational_metric_snapshots() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    payload = {
        "killmail_id": 870001,
        "killmail_hash": "overlap",
        "killmail_time": "2026-11-13T00:00:00Z",
        "solar_system_id": 31000005,
        "victim": {"ship_type_id": 1},
        "attackers": [],
    }
    event = normalize(payload, {31000005})
    assert event is not None
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
            (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
             residency_inference_allowed,source_name,source_version,source_url)
            VALUES (31000005,'Thera',11000001,false,true,true,'test','test','test')
            ON CONFLICT(solar_system_id) DO NOTHING"""
        )
        connection.commit()

        ingest(connection, [event], "archive", source_name="everef")
        ingest(connection, [event], "live", source_name="r2z2")
        collect_operational_metrics(
            connection,
            observed_at=datetime(2026, 11, 13, 1, tzinfo=UTC),
            esi_budget={"remaining": 19, "circuit_open": True},
        )

        cursor.execute(
            """SELECT accepted_count,deduplicated_count FROM ingestion_source_stats
               WHERE source_name='r2z2'"""
        )
        assert cursor.fetchone() == (0, 1)
        cursor.execute(
            "SELECT value->>'circuit_open' FROM operational_metrics WHERE metric_name='esi_error_budget'"
        )
        assert cursor.fetchone()[0] == "true"
        cursor.execute("SELECT count(*) FROM operational_metrics")
        assert cursor.fetchone()[0] == 4
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id=870001")
        cursor.execute("DELETE FROM killmails WHERE killmail_id=870001")


@pytest.mark.integration
def test_bulk_insert_metrics_count_all_execute_values_pages() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    payloads = [
        {
            "killmail_id": 850000 + index,
            "killmail_hash": f"bulk-{index}",
            "killmail_time": "2026-11-13T00:00:00Z",
            "solar_system_id": 31000005,
            "victim": {"ship_type_id": 1},
            "attackers": [],
        }
        for index in range(105)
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
        connection.commit()
        ingest(connection, events, "bulk", source_name="bulk_metric_test")
        ingest(connection, events, "bulk", source_name="bulk_metric_test")
        cursor.execute(
            """SELECT seen_count,accepted_count,deduplicated_count
               FROM ingestion_source_stats WHERE source_name='bulk_metric_test'"""
        )
        assert cursor.fetchone() == (210, 105, 105)
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 850000 AND 850104")
        cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 850000 AND 850104")
        cursor.execute("DELETE FROM ingestion_source_stats WHERE source_name='bulk_metric_test'")
