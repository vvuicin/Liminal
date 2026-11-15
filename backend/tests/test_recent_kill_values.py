"""zKill value enrichment uses public metadata without changing combat facts."""

import os
from datetime import UTC, datetime
from decimal import Decimal

import psycopg2
import pytest

from app.importers.zkill_values import backfill_recent_values, parse_zkill_values


def test_zkill_values_require_matching_system_time_and_valid_amount() -> None:
    occurred_at = datetime(2026, 11, 15, 9, 33, 16, tzinfo=UTC)
    wanted = {139935767: occurred_at}
    payload = [
        {"killmail_id": 139935767, "killmail_time": "2026-11-15T09:33:16Z",
         "solar_system_id": 31000513, "zkb": {"totalValue": 240681763.95}},
        {"killmail_id": 139935767, "killmail_time": "2026-11-15T09:33:17Z",
         "solar_system_id": 31000513, "zkb": {"totalValue": 99}},
        {"killmail_id": 7, "killmail_time": "2026-11-15T09:33:16Z",
         "solar_system_id": 31000513, "zkb": {"totalValue": 99}},
        {"killmail_id": 139935767, "killmail_time": "2026-11-15T09:33:16Z",
         "solar_system_id": 31000005, "zkb": {"totalValue": 99}},
    ]
    assert parse_zkill_values(payload, 31000513, wanted) == [
        (139935767, occurred_at, Decimal("240681763.95"))
    ]


@pytest.mark.integration
def test_recent_value_backfill_updates_only_display_value() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009991
    killmail_id = 88010051
    occurred_at = datetime(2026, 11, 15, 9, 33, 16, tzinfo=UTC)
    now = datetime(2026, 11, 15, 12, 45, tzinfo=UTC)
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (occurred_at.date(),))
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J135705',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO killmails
               (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                payload_hash,normalized_version,raw_json)
               VALUES (%s,%s,%s,'test','r2z2','unchanged','v1','{}')""",
            (killmail_id, occurred_at, system_id),
        )
        connection.commit()
        try:
            result = backfill_recent_values(
                connection, now=now, max_systems=1, system_id=system_id,
                fetcher=lambda selected, wanted: [
                    (killmail_id, occurred_at, Decimal("240681763.95"))
                ] if selected == system_id and killmail_id in wanted else [],
                pause=lambda _: None,
            )
            assert result.systems_checked == 1
            assert result.values_added == 1
            cursor.execute(
                """SELECT total_value_isk,payload_hash,raw_json
                   FROM killmails WHERE killmail_id=%s AND occurred_at=%s""",
                (killmail_id, occurred_at),
            )
            assert cursor.fetchone() == (Decimal("240681763.95"), "unchanged", {})
            assert backfill_recent_values(
                connection, now=now, max_systems=1, system_id=system_id,
                fetcher=lambda *_: pytest.fail("already valued kill was refetched"),
                pause=lambda _: None,
            ).systems_checked == 0
        finally:
            cursor.execute("DELETE FROM recent_kill_value_checks WHERE solar_system_id=%s", (system_id,))
            cursor.execute("DELETE FROM killmails WHERE killmail_id=%s", (killmail_id,))
            cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
            connection.commit()
