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
        for n in [0, 2, 7, 9, 14, 16, 21, 23, 28, 35]:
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
def test_holding_losses_support_all_residents_without_eviction_events():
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
        for n in [0, 2, 7, 9, 14, 16, 21, 23, 28, 35]:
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
        assert q.fetchall() == []
        q.execute("SELECT count(*) FROM eviction_event_structure_losses WHERE ruleset_id='holding-test'")
        assert q.fetchone()[0] == 0
        q.execute("""SELECT DISTINCT affected_corporation_id,correlation_kind
          FROM structure_loss_correlations WHERE ruleset_id='holding-test'""")
        assert q.fetchall() == [(21009774,"direct_resident_owner")]
        q.execute("""SELECT rationale->'affected_corporation_ids'
          FROM structure_loss_correlations WHERE ruleset_id='holding-test'""")
        assert q.fetchall() == [([21009772,21009773,21009774],)] * 2
        c.rollback()


@pytest.mark.integration
@pytest.mark.parametrize("tier",["medium_utility","high_residency"])
@pytest.mark.parametrize("allied",[False,True])
def test_unclassified_enemy_owner_persists_exclusion_for_report_fallback(tier, allied):
    import json
    from app.residency.episode_store import refresh_episode_projection
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    with psycopg2.connect(url) as c, c.cursor() as q:
        sid, local, owner = 31009771, 21009771, 21009770
        q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
          residency_inference_allowed,can_anchor_structures,has_npc_stations,
          source_name,source_version,source_url) VALUES
          (%s,'J997771',11000001,true,true,false,'test','test','test')""", (sid,))
        start = date(2026, 1, 1)
        for n in range(0, 71, 7):
            day = start + timedelta(days=n)
            q.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
            q.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,
              kills,encounters,active_pilot_ids,alliance_id) VALUES(%s,%s,%s,1,1,ARRAY[1]::bigint[],9900001)""", (local,sid,day))
        observed = start+timedelta(days=63)
        q.execute("""INSERT INTO killmails(killmail_id,occurred_at,solar_system_id,
          killmail_hash,source_name,payload_hash,normalized_version)
          VALUES(9999769,%s,%s,'test','test','test','test')""", (observed,sid))
        q.execute("""INSERT INTO killmail_participants(killmail_id,occurred_at,participant_index,
          role,character_id,corporation_id,event_corporation_id,alliance_id,event_alliance_id)
          VALUES(9999769,%s,0,'attacker',1,%s,%s,9900001,9900001)""", (observed,local,local))
        q.execute("""INSERT INTO structure_loss_events(killmail_id,occurred_at,solar_system_id,
          owner_corporation_id,structure_type_id,structure_tier,attacker_summary)
          VALUES(9999770,%s,%s,%s,%s,%s,%s::jsonb)""",
          (start+timedelta(days=70),sid,owner,35832 if tier=="high_residency" else 12235,tier,json.dumps({
              "corporation_ids":[21009772 if allied else local],"alliance_ids":[9900001]})))
        refresh_episode_projection(c, as_of=start+timedelta(days=75), ruleset_id="enemy-home-test", commit=False)
        q.execute("""SELECT eligible_for_assessment,rationale->>'reason'
          FROM structure_loss_correlations WHERE ruleset_id='enemy-home-test' AND killmail_id=9999770""")
        assert q.fetchall() == [(False,"destroyed_by_resident_alliance" if allied else "destroyed_by_established_residents")]
        q.execute("""SELECT count(*) FROM residency_history
          WHERE ruleset_id='enemy-home-test' AND entity_id=%s""", (owner,))
        assert q.fetchone()[0] == 0
        if allied:
            # Keep the stale daily alliance populated while raw observations
            # show ambiguous same-day membership. The loader must preserve it.
            q.execute("""INSERT INTO killmail_participants(killmail_id,occurred_at,participant_index,
              role,character_id,corporation_id,event_corporation_id,alliance_id,event_alliance_id)
              VALUES(9999769,%s,1,'attacker',2,%s,%s,NULL,NULL)""", (observed,local,local))
            from app.residency.episode_store import load_assessments
            assessment = load_assessments(c,as_of=start+timedelta(days=75),system_id=sid)[sid][owner]
            assert assessment.evidence["excluded_home_losses"] == {}
        c.rollback()


@pytest.mark.integration
@pytest.mark.parametrize("algorithm", ["corp-residency-v12", "corp-residency-v16", "corp-residency-v17", "corp-residency-v18", "corp-residency-v19"])
def test_old_active_episode_version_is_not_rewritten_by_new_engine(algorithm):
    import json
    from app.residency.episode_store import refresh_episode_projection
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    with psycopg2.connect(url) as c, c.cursor() as q:
        q.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        active = q.fetchone()[0]
        q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
          residency_inference_allowed,can_anchor_structures,has_npc_stations,
          source_name,source_version,source_url) VALUES
          (31009769,'J997769',11000001,true,true,false,'test','test','test')""")
        q.execute("""INSERT INTO corp_residency_scores(corporation_id,solar_system_id,
          config_version,score,confidence,system_concentration_ratio,feature_breakdown,computed_at,ruleset_id)
          VALUES(21009769,31009769,%s,80,.8,0,%s::jsonb,now(),%s)""",
          (algorithm,json.dumps({"disposition":"resident_candidate","as_of":"2026-11-15",
                       "evidence":{"algorithm":algorithm}}),active))
        for n in [0,2,7,9,14,16,21,23,28,35]:
            day = date(2026,10,1) + timedelta(days=n)
            q.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
            q.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,
              kills,encounters,active_pilot_ids) VALUES(21009769,31009769,%s,1,1,ARRAY[1]::bigint[])""", (day,))
        refresh_episode_projection(c, as_of=date(2026,11,16), ruleset_id=active, commit=False)
        q.execute("SELECT config_version,feature_breakdown->>'as_of' FROM corp_residency_scores WHERE ruleset_id=%s AND corporation_id=21009769", (active,))
        assert q.fetchall() == [(algorithm,"2026-11-15")]
        from app.history.materialize import materialize_history_as_of
        q.execute("SELECT count(*) FROM residency_history WHERE ruleset_id=%s", (active,))
        before = q.fetchone()[0]
        result = materialize_history_as_of(c, as_of=date(2026,11,16), ruleset_id=active, commit=False)
        assert result.written_observations == 0
        q.execute("SELECT count(*) FROM residency_history WHERE ruleset_id=%s", (active,))
        assert q.fetchone()[0] == before
        c.rollback()
