import json
import os
from datetime import UTC, datetime

import psycopg2
import pytest


@pytest.mark.integration
@pytest.mark.parametrize("algorithm", ["corp-residency-v12", "corp-residency-v16", "corp-residency-v17", "corp-residency-v18", "corp-residency-v19"])
@pytest.mark.parametrize("reason",["destroyed_by_established_residents","destroyed_by_resident_alliance","unconfirmed_owner_opposed_local_alliance"])
def test_report_keeps_stale_potential_and_holding_resident_without_three_recent_days(monkeypatch, reason, algorithm):
    from app.api.routes import systems
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    sid = 31009776
    ruleset = "episode-report-test"
    with psycopg2.connect(url) as c, c.cursor() as q:
        q.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        original = q.fetchone()[0]
        try:
            q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
              residency_inference_allowed,can_anchor_structures,has_npc_stations,
              source_name,source_version,source_url) VALUES
              (%s,'J997776',11000001,true,true,false,'test','test','test')""", (sid,))
            for cid, disposition, count, structure in [
                (21009776, "potential_resident", 2, False), (21009775, "resident_candidate", 0, True),
            ]:
                evidence = {"algorithm": algorithm, "structure_supported": structure,
                    "observed_activity": {"active_days": count,"active_weeks":2,"unique_pilots":1,"local_losses":0},
                    "observation_limitations": {"coverage_ratio":1,"coverage_below_recommended":False,"absence_is_not_evidence_of_absence":True},
                    "persistence": {"days_since_last_active":80,"last_active_day":None},
                    "eviction_assessment": {"status":"possible_eviction" if structure else None}}
                q.execute("""INSERT INTO corp_residency_scores(corporation_id,solar_system_id,
                  config_version,score,confidence,system_concentration_ratio,feature_breakdown,computed_at,ruleset_id)
                  VALUES(%s,%s,%s,80,.8,0,%s::jsonb,%s,%s)""",
                  (cid,sid,algorithm,json.dumps({"disposition":disposition,"as_of":"2026-11-16","evidence":evidence}),datetime.now(UTC),ruleset))
            q.execute("UPDATE active_history_ruleset SET ruleset_id=%s", (ruleset,))
            q.execute("""INSERT INTO structure_loss_events(killmail_id,occurred_at,solar_system_id,
              owner_corporation_id,structure_type_id,structure_tier)
              VALUES(9999776,'2026-11-09',%s,21009770,35832,'high_residency')""", (sid,))
            q.execute("""INSERT INTO structure_loss_correlations(killmail_id,affected_corporation_id,
              correlation_kind,eligible_for_assessment,rationale,computed_at,ruleset_id)
              VALUES(9999776,NULL,'not_assessable',false,'{"reason":"attacker_staging"}',now(),%s)""", (ruleset,))
            c.commit()
            monkeypatch.setattr(systems, "connect_database", lambda: psycopg2.connect(url))
            for cid in [21009776, 21009775, 21009774]:
                q.execute("""INSERT INTO residency_history(entity_type,entity_id,solar_system_id,
                  valid_from,valid_to,status,confidence,summary_evidence,config_version,ruleset_id)
                  VALUES('corporation',%s,%s,'2026-01-01','2026-04-01','likely_moved_out',.8,
                  '{}','corp-residency-v12',%s)""", (cid,sid,ruleset))
            q.execute("""INSERT INTO residency_history(entity_type,entity_id,solar_system_id,
              valid_from,valid_to,status,confidence,summary_evidence,config_version,ruleset_id)
              VALUES('corporation',21009774,%s,'2026-05-01','2026-06-01','likely_evicted',.8,
              '{}','corp-residency-v12',%s)""", (sid,ruleset))
            q.execute("""UPDATE structure_loss_correlations
              SET rationale=%s::jsonb
              WHERE killmail_id=9999776 AND ruleset_id=%s""", (json.dumps({"reason":reason}),ruleset))
            c.commit()
            report = systems.system_report("J997776")
            assert [r["corporation_id"] for r in report["potential_residents"]] == [21009776]
            assert [r["corporation_id"] for r in report["current_likely_residents"]] == [21009775]
            assert report["score_version"] == algorithm
            assert "eviction_events" not in report
            assert "eviction_assessment" not in report["current_likely_residents"][0]
            assert report["possible_past_residents"] == []
            assert len(report["historical_residents"]) == 4
            assert [(r["corporation_id"],r["status"]) for r in report["past_residents"]] == [
                (21009774,"likely_evicted")]
            assert report["potential_residents"][0]["residency_evidence"]["algorithm"] == algorithm
            # A current holding resident needs no historical episode to stay out
            # of the possible-past fallback, including while v16 is active.
            q.execute("""DELETE FROM residency_history
              WHERE entity_id=21009775 AND ruleset_id=%s""", (ruleset,))
            q.execute("""UPDATE structure_loss_events SET owner_corporation_id=21009775
              WHERE killmail_id=9999776""")
            q.execute("""UPDATE structure_loss_correlations SET rationale='{}'
              WHERE killmail_id=9999776 AND ruleset_id=%s""", (ruleset,))
            c.commit()
            assert systems.system_report("J997776")["possible_past_residents"] == []
            q.execute("DELETE FROM corp_residency_scores WHERE ruleset_id=%s", (ruleset,))
            q.execute("""INSERT INTO residency_history(entity_type,entity_id,solar_system_id,
              valid_from,valid_to,status,confidence,summary_evidence,config_version,ruleset_id)
              VALUES('corporation',21009776,%s,'2026-06-01','2026-07-01','likely_moved_out',.8,
              '{}','corp-residency-v12',%s)""", (sid,ruleset))
            c.commit()
            assert systems.system_report("J997776")["score_version"] == "corp-residency-v12"
        finally:
            c.rollback()
            q.execute("UPDATE active_history_ruleset SET ruleset_id=%s", (original,))
            q.execute("DELETE FROM corp_residency_scores WHERE ruleset_id=%s", (ruleset,))
            q.execute("DELETE FROM residency_history WHERE ruleset_id=%s", (ruleset,))
            q.execute("DELETE FROM structure_loss_correlations WHERE ruleset_id=%s", (ruleset,))
            q.execute("DELETE FROM structure_loss_events WHERE killmail_id=9999776")
            q.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (sid,))
            c.commit()
