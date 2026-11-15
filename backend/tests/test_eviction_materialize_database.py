"""Eviction assessment must distinguish the structure battle from later activity."""
from __future__ import annotations

import os
from datetime import UTC, datetime

import psycopg2
import pytest

from app.evictions.materialize_events import refresh_eviction_events


@pytest.mark.integration
def test_battle_day_defenders_do_not_count_as_post_loss_residency() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id = 31009986
    resident_id = 21009986
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J986A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-07-01')")
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-08-01')")
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-09-01')")
        cursor.execute(
            """INSERT INTO data_coverage_daily(solar_system_id,day,everef_imported)
               SELECT %s,day::date,true FROM generate_series('2026-07-20'::date,
                 '2026-10-20'::date,interval '1 day') day""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO corp_system_daily
               (corporation_id,solar_system_id,day,kills,losses,encounters,active_pilot_ids)
               SELECT %s,%s,day::date,1,0,1,ARRAY[91009986]::bigint[]
               FROM generate_series('2026-08-20'::date,'2026-09-10'::date,interval '2 days') day""",
            (resident_id, system_id),
        )
        cursor.execute(
            """INSERT INTO corp_system_daily
               (corporation_id,solar_system_id,day,kills,losses,encounters,active_pilot_ids)
               VALUES (%s,%s,'2026-09-18',0,3,3,ARRAY[91009986]::bigint[]),
                      (%s,%s,'2026-09-19',0,2,2,ARRAY[91009986]::bigint[])""",
            (resident_id, system_id, resident_id, system_id),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier)
               VALUES (9999861,'2026-09-18T23:00:00Z',%s,21009987,1,'high_residency'),
                      (9999862,'2026-09-19T03:00:00Z',%s,21009987,1,'medium_utility')""",
            (system_id, system_id),
        )
        cursor.execute(
            """INSERT INTO structure_loss_correlations
               (killmail_id,affected_corporation_id,correlation_kind,
                eligible_for_assessment,rationale,computed_at)
               VALUES (9999861,%s,'co_defender_resident',true,'{}',now()),
                      (9999862,%s,'co_defender_resident',true,'{}',now())""",
            (resident_id, resident_id),
        )
        cursor.execute(
            """INSERT INTO residency_history
               (entity_type,entity_id,solar_system_id,valid_from,valid_to,status,
                confidence,summary_evidence,config_version,first_observed_at,
                last_observed_at,departure_reason)
               VALUES ('corporation',%s,%s,'2026-08-20','2026-10-07',
                 'likely_moved_out',.9,'{}','corp-residency-v11',
                 '2026-08-20','2026-10-07','no_activity_after_covered_window')""",
            (resident_id, system_id),
        )
        connection.commit()
        refresh_eviction_events(connection, as_of=datetime(2026, 10, 20, tzinfo=UTC))
        cursor.execute(
            """SELECT status,post_loss_metrics->>'active_days',
                      post_loss_metrics->>'days' FROM eviction_events
               WHERE solar_system_id=%s AND affected_corporation_id=%s""",
            (system_id, resident_id),
        )
        assert cursor.fetchone() == ("likely_evicted", "0", "30")
        cursor.execute(
            "SELECT status,departure_reason FROM residency_history WHERE entity_id=%s AND solar_system_id=%s",
            (resident_id, system_id),
        )
        assert cursor.fetchone() == ("likely_evicted", "eligible_structure_loss_and_inactivity")
        cursor.execute("DELETE FROM eviction_assessments WHERE event_id IN (SELECT event_id FROM eviction_events WHERE solar_system_id=%s)", (system_id,))
        cursor.execute("DELETE FROM eviction_event_structure_losses WHERE event_id IN (SELECT event_id FROM eviction_events WHERE solar_system_id=%s)", (system_id,))
        cursor.execute("DELETE FROM eviction_events WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM residency_history WHERE entity_id=%s AND solar_system_id=%s", (resident_id, system_id))
        cursor.execute("DELETE FROM structure_loss_correlations WHERE killmail_id IN (9999861,9999862)")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id IN (9999861,9999862)")
        cursor.execute("DELETE FROM corp_system_daily WHERE corporation_id=%s", (resident_id,))
        cursor.execute("DELETE FROM data_coverage_daily WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
