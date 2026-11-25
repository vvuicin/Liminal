"""Previously verified history must survive ordinary rolling retention."""
import os
from dataclasses import replace
from datetime import date, timedelta

import psycopg2
import pytest

from app.residency.episode_store import load_assessments, refresh_episode_projection
from app.residency.episodes import DEFAULT_EPISODE_CONFIG

SID, CID = 31009691, 21009691
START = date(2029, 1, 1)
PATTERN = [0, 2, 7, 9, 14, 16, 21, 23, 28, 35]


@pytest.fixture
def boundary_db():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL required")
    c = psycopg2.connect(url)
    with c.cursor() as q:
        q.execute("""INSERT INTO wormhole_systems(solar_system_id,j_name,region_id,
          residency_inference_allowed,can_anchor_structures,has_npc_stations,
          source_name,source_version,source_url) VALUES
          (%s,'J996691',11000001,true,true,false,'test','test','test')""", (SID,))
        for n in range(440):
            day = START + timedelta(days=n)
            q.execute("SELECT ensure_liminal_monthly_partitions(%s)", (day.replace(day=1),))
            q.execute("""INSERT INTO archive_import_runs(day,source_url,status)
              VALUES(%s,'test','completed') ON CONFLICT(day) DO UPDATE SET status='completed'""", (day,))
        for n in PATTERN:
            add_activity(q, n)
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def add_activity(q, n):
    q.execute("""INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,
      kills,encounters,active_pilot_ids) VALUES(%s,%s,%s,1,1,ARRAY[1]::bigint[])""",
      (CID, SID, START + timedelta(days=n)))


def refresh(c, n, **kwargs):
    refresh_episode_projection(c, as_of=START+timedelta(days=n),
                               ruleset_id="boundary-test", commit=False, **kwargs)


def histories(c):
    with c.cursor() as q:
        q.execute("""SELECT status,last_observed_at::date FROM residency_history
          WHERE ruleset_id='boundary-test' AND entity_id=%s ORDER BY valid_from""", (CID,))
        return q.fetchall()


@pytest.mark.integration
def test_boundary_recovery_successive_refresh_and_expiry(boundary_db):
    c = boundary_db
    # Cold recovery can use physically retained facts outside the public year.
    refresh(c, 365)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    with c.cursor() as q:
        q.execute("""SELECT (feature_breakdown->'evidence'->>'year_active_days')::integer
          FROM corp_residency_scores WHERE ruleset_id='boundary-test' AND corporation_id=%s""", (CID,))
        assert q.fetchone()[0] == 9  # Private qualification context is not public activity.
    with c.cursor() as q:
        q.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s AND day<%s",
                  (SID, START+timedelta(days=10)))
        q.execute("DELETE FROM archive_import_runs WHERE day<%s", (START+timedelta(days=10),))
    refresh(c, 375)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    refresh(c, 376)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    refresh(c, 410)
    assert histories(c) == []


@pytest.mark.integration
def test_source_correction_invalidates_boundary_certificate(boundary_db):
    from app.history.source_revisions import record_source_change
    c = boundary_db
    refresh(c, 365)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    with c.cursor() as q:
        q.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s AND day=%s", (SID, START))
    record_source_change(c, START, "test-correction")
    refresh(c, 366)
    assert histories(c) == []


@pytest.mark.integration
def test_new_live_facts_do_not_invalidate_old_establishment(boundary_db):
    from app.history.source_revisions import record_source_change
    c = boundary_db
    refresh(c, 365)
    with c.cursor() as q:
        q.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s AND day<%s",
                  (SID,START+timedelta(days=10)))
    record_source_change(c, START+timedelta(days=365), "live")
    refresh(c, 366)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]


@pytest.mark.integration
def test_boundary_return_keeps_real_support_dates_and_separates_episodes(boundary_db):
    c = boundary_db
    refresh(c, 365)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    with c.cursor() as q:
        q.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s AND day<%s",
                  (SID, START+timedelta(days=10)))
        add_activity(q, 366)
        add_activity(q, 373)
    refresh(c, 373)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35)),
                            ("current_resident", START+timedelta(days=373))]
    # A different config cannot inherit proof, even with the same version text.
    refresh(c, 374, config=replace(DEFAULT_EPISODE_CONFIG, resident_days=11))
    assert histories(c) == []


@pytest.mark.integration
def test_certificate_cannot_flow_backward_in_time_or_between_rulesets(boundary_db):
    c = boundary_db
    refresh(c, 365)
    assert histories(c) == [("likely_moved_out", START+timedelta(days=35))]
    with c.cursor() as q:
        q.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s AND day<%s",
                  (SID, START+timedelta(days=10)))
    # SELECT-only evaluator uses active/explicit namespace, and rejects a
    # certificate evaluated using facts later than the historical assessment.
    data = load_assessments(c, as_of=START+timedelta(days=100), system_id=SID,
                            ruleset_id="boundary-test")
    assert not data[SID][CID].episodes
    data = load_assessments(c, as_of=START+timedelta(days=375), system_id=SID,
                            ruleset_id="other-ruleset")
    assert not data[SID][CID].episodes
