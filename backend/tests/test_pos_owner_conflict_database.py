"""Losing one's own POS towers is home evidence, not visitor combat."""
from __future__ import annotations

import os
from datetime import date

import psycopg2
import pytest

from app.residency.materialize import _load_potential_conflicts


@pytest.mark.integration
def test_own_pos_losses_do_not_suppress_residency_as_hostile_conflicts() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    system_id, owner, resident, attacker = 31009984, 21009984, 21009983, 21009982
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J984A',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions('2026-01-01')")
        cursor.execute(
            """INSERT INTO killmails
               (killmail_id,occurred_at,solar_system_id,killmail_hash,source_name,
                payload_hash,normalized_version)
               SELECT 9998400+n,'2026-01-03'::timestamptz+n*interval '1 day',
                      %s,n::text,'test',n::text,'test'
               FROM generate_series(0,11) AS n""",
            (system_id,),
        )
        cursor.execute(
            """INSERT INTO killmail_participants
               (killmail_id,occurred_at,participant_index,role,corporation_id)
               SELECT killmail_id,occurred_at,0,'victim',
                      CASE WHEN killmail_id < 9998406 THEN %s ELSE %s END
               FROM killmails WHERE killmail_id BETWEEN 9998400 AND 9998411""",
            (owner, resident),
        )
        cursor.execute(
            """INSERT INTO killmail_participants
               (killmail_id,occurred_at,participant_index,role,corporation_id)
               SELECT killmail_id,occurred_at,1,'attacker',
                      CASE WHEN killmail_id < 9998406 THEN %s ELSE %s END
               FROM killmails WHERE killmail_id BETWEEN 9998400 AND 9998411""",
            (resident, attacker),
        )
        cursor.execute(
            """INSERT INTO structure_loss_events
               (killmail_id,occurred_at,solar_system_id,owner_corporation_id,
                structure_type_id,structure_tier)
               SELECT killmail_id,occurred_at,solar_system_id,%s,20060,'medium_utility'
               FROM killmails WHERE killmail_id BETWEEN 9998400 AND 9998405""",
            (owner,),
        )
        conflicts = _load_potential_conflicts(
            cursor,
            residents={(resident, system_id)},
            potentials={(owner, system_id), (attacker, system_id)},
            first_day=date(2026, 1, 1),
            as_of=date(2026, 1, 31),
            conflict_window_days=7,
        )
        assert (owner, system_id) not in conflicts
        assert conflicts[(attacker, system_id)].opposing_events == 6
        cursor.execute("DELETE FROM structure_loss_events WHERE killmail_id BETWEEN 9998400 AND 9998405")
        cursor.execute("DELETE FROM killmail_participants WHERE killmail_id BETWEEN 9998400 AND 9998411")
        cursor.execute("DELETE FROM killmails WHERE killmail_id BETWEEN 9998400 AND 9998411")
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
