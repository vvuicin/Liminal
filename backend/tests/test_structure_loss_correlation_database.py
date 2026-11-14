import os
from datetime import datetime

import psycopg2
import pytest

from app.evictions.materialize import refresh_structure_loss_correlations


@pytest.mark.integration
def test_materializer_records_direct_and_holding_corp_correlations() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id, direct_corp, resident_corp, holding_corp = 31009996, 21009996, 21009995, 21009994
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J222222',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute(
            "INSERT INTO corporations(corporation_id,is_npc,alliance_id) VALUES (%s,false,%s),(%s,false,%s),(%s,false,%s)",
            (direct_corp, 99009996, resident_corp, 99009995, holding_corp, 99009995),
        )
        cursor.execute(
            """INSERT INTO corp_residency_scores
               (corporation_id,solar_system_id,config_version,score,confidence,
                system_concentration_ratio,feature_breakdown,computed_at)
               VALUES (%s,%s,'corp-residency-v11',80,.9,1,'{"disposition":"resident_candidate"}',now()),
                      (%s,%s,'corp-residency-v11',70,.8,1,'{"disposition":"resident_candidate"}',now())""",
            (direct_corp, system_id, resident_corp, system_id),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,owner_alliance_id,
                structure_type_id,structure_tier,co_defender_corp_ids,attacker_summary)
               VALUES (99009961,%s,%s,%s,99009996,1,'high_residency','{}','{}'),
                      (99009962,%s,%s,%s,99009995,1,'high_residency','{}','{}')""",
            (datetime(2026, 11, 1), system_id, direct_corp, datetime(2026, 11, 2), system_id, holding_corp),
        )
        connection.commit()

        result = refresh_structure_loss_correlations(connection)
        assert result.processed_losses >= 2
        cursor.execute(
            """SELECT killmail_id,affected_corporation_id,correlation_kind,eligible_for_assessment
               FROM structure_loss_correlations WHERE killmail_id IN (99009961,99009962)
               ORDER BY killmail_id"""
        )
        assert cursor.fetchall() == [
            (99009961, direct_corp, "direct_resident_owner", True),
            (99009962, resident_corp, "same_alliance_resident", True),
        ]

        cursor.execute("DELETE FROM structure_loss_correlations WHERE killmail_id IN (99009961,99009962)")
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id IN (99009961,99009962)")
        cursor.execute("DELETE FROM corp_residency_scores WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM corporations WHERE corporation_id IN (%s,%s,%s)", (direct_corp, resident_corp, holding_corp))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
