import os
from datetime import date, timedelta

import psycopg2
import pytest


@pytest.mark.integration
def test_episode_projection_is_idempotent_isolated_and_uses_real_evidence_dates():
    from app.residency.episode_store import load_assessments, refresh_episode_projection
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    with psycopg2.connect(url) as c, c.cursor() as q:
        q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
          residency_inference_allowed,can_anchor_structures,has_npc_stations,
          source_name,source_version,source_url) VALUES
          (31009777,'J997777',11000001,true,true,false,'test','test','test')""")
        start = date(2026, 1, 1)
        for n in [0, 7, 14, 21, 28, 35]:
            day = start + timedelta(days=n)
            q.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
            q.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,kills,
              encounters,active_pilot_ids) VALUES(21009777,31009777,%s,1,1,ARRAY[1]::bigint[])""", (day,))
        for n in range(131):
            day = start + timedelta(days=n)
            q.execute("""INSERT INTO archive_import_runs(day,source_url,status) VALUES(%s,'test','completed')
              ON CONFLICT(day) DO UPDATE SET status='completed'""", (day,))
        before = c.get_transaction_status()
        data = load_assessments(c, as_of=start + timedelta(days=35), system_id=31009777)
        assert data[31009777][21009777].status == "resident"
        assert c.get_transaction_status() == before
        for _ in range(2):
            refresh_episode_projection(c, as_of=start + timedelta(days=130), ruleset_id="episode-test", commit=False)
        q.execute("""SELECT status,last_observed_at::date FROM residency_history
          WHERE ruleset_id='episode-test' AND entity_id=21009777""")
        assert q.fetchall() == [("likely_moved_out", date(2026, 2, 5))]
        q.execute("SELECT count(*) FROM corp_residency_scores WHERE ruleset_id='episode-test'")
        assert q.fetchone()[0] == 1
        c.rollback()


@pytest.mark.integration
def test_one_holding_campaign_projects_individual_events_for_all_residents():
    from app.residency.episode_store import refresh_episode_projection
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    with psycopg2.connect(url) as c, c.cursor() as q:
        sid = 31009774
        q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
          residency_inference_allowed,can_anchor_structures,has_npc_stations,
          source_name,source_version,source_url) VALUES
          (%s,'J997774',11000001,true,true,false,'test','test','test')""", (sid,))
        start = date(2026, 1, 1)
        for n in [0, 7, 14, 21, 28, 35]:
            day = start + timedelta(days=n)
            q.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
            for cid in [21009772, 21009773]:
                q.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,
                  kills,encounters,active_pilot_ids) VALUES(%s,%s,%s,1,1,ARRAY[1]::bigint[])""", (cid,sid,day))
        for kid, n in [(9999771,40), (9999772,41)]:
            q.execute("""INSERT INTO structure_loss_events(killmail_id,occurred_at,solar_system_id,
              owner_corporation_id,structure_type_id,structure_tier,attacker_summary)
              VALUES(%s,%s,%s,21009774,35832,'high_residency','{"corporation_ids":[21009775]}')""",
              (kid,start+timedelta(days=n),sid))
        for _ in range(2):
            refresh_episode_projection(c, as_of=start+timedelta(days=50), ruleset_id="holding-test", commit=False)
        q.execute("""SELECT affected_corporation_id,status FROM eviction_events
          WHERE ruleset_id='holding-test' ORDER BY affected_corporation_id""")
        assert q.fetchall() == [(21009772,"possible_eviction"),(21009773,"possible_eviction"),(21009774,"possible_eviction")]
        q.execute("SELECT count(*) FROM eviction_event_structure_losses WHERE ruleset_id='holding-test'")
        assert q.fetchone()[0] == 6
        q.execute("""SELECT DISTINCT affected_corporation_id,correlation_kind
          FROM structure_loss_correlations WHERE ruleset_id='holding-test'""")
        assert q.fetchall() == [(21009774,"direct_resident_owner")]
        c.rollback()
