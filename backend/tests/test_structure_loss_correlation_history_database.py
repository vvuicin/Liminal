"""Historic structure losses use resident evidence from before the loss."""
from __future__ import annotations

import os

import psycopg2
import pytest

from app.evictions.materialize import refresh_structure_loss_correlations


@pytest.mark.integration
def test_later_resident_score_cannot_replace_loss_time_defender() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id, former_resident, later_resident = 31009985, 21009985, 21009984
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J985A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO corporations(corporation_id,is_npc)
               VALUES (%s,false),(%s,false)""",
            (former_resident, later_resident),
        )
        cursor.execute(
            """INSERT INTO residency_observations
               (entity_type,entity_id,solar_system_id,observed_at,window_start,window_end,
                score,confidence,disposition,config_version)
               VALUES ('corporation',%s,%s,'2026-09-16T00:00:00Z','2026-06-19','2026-09-16',
                       90,.9,'resident','corp-residency-v11'),
                      ('corporation',%s,%s,'2026-10-10T00:00:00Z','2026-07-13','2026-10-10',
                       95,.9,'resident','corp-residency-v11')""",
            (former_resident, system_id, later_resident, system_id),
        )
        cursor.execute(
            """INSERT INTO corp_residency_scores
               (corporation_id,solar_system_id,config_version,score,confidence,
                system_concentration_ratio,feature_breakdown,computed_at)
               VALUES (%s,%s,'corp-residency-v11',95,.9,1,
                       '{"disposition":"resident_candidate"}',now())""",
            (later_resident, system_id),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier,co_defender_corp_ids)
               VALUES (9999851,'2026-09-18T23:00:00Z',%s,21009983,1,
                       'high_residency',ARRAY[%s]::bigint[])""",
            (system_id, former_resident),
        )
        connection.commit()
        refresh_structure_loss_correlations(connection)
        refresh_structure_loss_correlations(connection)
        cursor.execute(
            """SELECT affected_corporation_id,correlation_kind,eligible_for_assessment
               FROM structure_loss_correlations WHERE killmail_id=9999851"""
        )
        assert cursor.fetchone() == (former_resident, "co_defender_resident", True)
        cursor.execute("DELETE FROM structure_loss_correlations WHERE killmail_id=9999851")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id=9999851")
        cursor.execute("DELETE FROM corp_residency_scores WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM residency_observations WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM corporations WHERE corporation_id IN (%s,%s)", (former_resident, later_resident))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
