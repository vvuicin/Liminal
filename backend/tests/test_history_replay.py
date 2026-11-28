"""Candidate history rebuilds preserve the last public view until verified."""

from dataclasses import replace
from datetime import UTC, date, datetime
import os

import psycopg2
import pytest

from app.history.ruleset import current_ruleset_id
from app.history import replay
from app.history.source_revisions import record_source_change
from app.cli.rebuild_history_ruleset import run_once
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG


def test_watch_waits_for_live_and_recent_archive_recovery() -> None:
    from app.cli.rebuild_history_ruleset import replay_watch_ready

    now = datetime(2026, 11, 28, 4, tzinfo=UTC)
    assert not replay_watch_ready(now=now, completed_through=date(2026, 11, 27),
                                  retry_required=False, live_phase="updating",
                                  archive_phase="current", historical_finished_on=now.date())
    assert not replay_watch_ready(now=now, completed_through=date(2026, 11, 26),
                                  retry_required=False, live_phase="current",
                                  archive_phase="current", historical_finished_on=now.date())
    assert not replay_watch_ready(now=now, completed_through=date(2026, 11, 27),
                                  retry_required=False, live_phase="current",
                                  archive_phase="updating", historical_finished_on=now.date())
    assert not replay_watch_ready(now=now, completed_through=date(2026, 11, 27),
                                  retry_required=False, live_phase="current",
                                  archive_phase="current", historical_finished_on=None)
    assert replay_watch_ready(now=now, completed_through=date(2026, 11, 27),
                              retry_required=False, live_phase="current",
                              archive_phase="current", historical_finished_on=now.date())


def test_rule_fingerprint_changes_with_threshold_and_is_stable() -> None:
    first = current_ruleset_id()
    assert first == current_ruleset_id()
    tuned = replace(DEFAULT_RESIDENCY_CONFIG, minimum_resident_active_weeks=4)
    assert current_ruleset_id(corporation_config=tuned) != first


@pytest.mark.integration
def test_derived_retirement_keeps_one_rollback_generation_and_source_facts() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (31009870,'J988870',11000001,true,false,true,'test','test','test')"""
        )
        cursor.execute(
            """INSERT INTO residency_history
               (entity_type,entity_id,solar_system_id,valid_from,status,confidence,
                summary_evidence,config_version,ruleset_id)
               VALUES
               ('corporation',21009870,31009870,'2035-01-01','current_resident',.8,'{}','test','old'),
               ('corporation',21009871,31009870,'2035-01-01','current_resident',.8,'{}','test','previous'),
               ('corporation',21009872,31009870,'2035-01-01','current_resident',.8,'{}','test','new')"""
        )
        cursor.execute(
            """INSERT INTO source_fact_revisions(day,kind)
               VALUES ('2035-01-01','combat')"""
        )
        cursor.execute(
            """INSERT INTO historical_replay_runs
               (ruleset_id,selected_days,source_revision,checkpoint_index,status)
               VALUES ('old',ARRAY['2035-01-01'::date],0,8,'failed')"""
        )
        cursor.execute(
            """UPDATE active_history_ruleset
               SET ruleset_id='new',previous_ruleset_id='previous'"""
        )
        connection.commit()
        replay.retire_obsolete_rulesets(connection, target_ruleset_id="new")
        cursor.execute(
            """SELECT ruleset_id FROM residency_history WHERE solar_system_id=31009870
               ORDER BY ruleset_id"""
        )
        assert [row[0] for row in cursor.fetchall()] == ["new", "previous"]
        cursor.execute("SELECT count(*) FROM historical_replay_runs WHERE ruleset_id='old'")
        assert cursor.fetchone()[0] == 0
        with pytest.raises(ValueError, match="previous public"):
            replay.rollback_ruleset(connection, "old")
        connection.rollback()
        replay.rollback_ruleset(connection, "previous")
        cursor.execute(
            """SELECT ruleset_id,previous_ruleset_id,automation_paused
               FROM active_history_ruleset"""
        )
        assert cursor.fetchone() == ("previous", "new", True)
        cursor.execute(
            """SELECT count(*) FROM source_fact_revisions
               WHERE day='2035-01-01' AND kind='combat'"""
        )
        assert cursor.fetchone()[0] == 1
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='legacy',previous_ruleset_id=NULL,automation_paused=false")
        cursor.execute("DELETE FROM residency_history WHERE solar_system_id=31009870")
        cursor.execute("DELETE FROM source_fact_revisions WHERE day='2035-01-01'")
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=31009870")
        connection.commit()


@pytest.mark.integration
def test_scheduler_skips_unchanged_active_rules() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            "UPDATE active_history_ruleset SET ruleset_id=%s WHERE singleton=true",
            (current_ruleset_id(),),
        )
        connection.commit()
        assert run_once(connection).skipped
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='legacy'")
        connection.commit()


@pytest.mark.integration
def test_failed_candidate_resumes_without_changing_active_history(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    days = (date(2035, 1, 1), date(2035, 1, 2), date(2035, 1, 3))
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO archive_import_runs(day,source_url,status)
               VALUES (%s,'test','completed') ON CONFLICT(day) DO UPDATE SET status='completed'""",
            [(day,) for day in days],
        )
        connection.commit()
        real_materialize = replay.materialize_history_as_of

        def fail_on_second_day(db, *, as_of, **kwargs):
            if as_of == days[1]:
                raise RuntimeError("interrupted checkpoint")
            return real_materialize(db, as_of=as_of, **kwargs)

        monkeypatch.setattr(replay, "materialize_history_as_of", fail_on_second_day)
        with pytest.raises(RuntimeError, match="interrupted checkpoint"):
            replay.rebuild_candidate(
                connection, ruleset_id="test-resume", archive_count=3,
                observation_interval_days=1,
            )
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset")
        assert cursor.fetchone()[0] == "legacy"
        cursor.execute(
            "SELECT status,checkpoint_index FROM historical_replay_runs WHERE ruleset_id='test-resume'"
        )
        assert cursor.fetchone() == ("failed", 0)
        monkeypatch.setattr(replay, "materialize_history_as_of", real_materialize)
        result = replay.rebuild_candidate(
            connection, ruleset_id="test-resume", archive_count=3,
            observation_interval_days=1,
        )
        assert result.completed_checkpoints == 3
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset")
        assert cursor.fetchone()[0] == "test-resume"
        assert replay.rebuild_candidate(
            connection, ruleset_id="test-resume", archive_count=3
        ).skipped
        replay.rollback_ruleset(connection, "legacy")
        cursor.execute("SELECT ruleset_id,automation_paused FROM active_history_ruleset")
        assert cursor.fetchone() == ("legacy", True)
        cursor.execute("UPDATE active_history_ruleset SET automation_paused=false")
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id='test-resume'")
        cursor.execute("DELETE FROM archive_import_runs WHERE day=ANY(%s)", (list(days),))
        connection.commit()


@pytest.mark.integration
def test_late_source_revision_restarts_candidate_before_promotion(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    days = (date(2035, 2, 1), date(2035, 2, 2))
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO archive_import_runs(day,source_url,status) VALUES (%s,'test','completed')",
            [(day,) for day in days],
        )
        connection.commit()
        real_materialize = replay.materialize_history_as_of
        first_day_calls = 0

        def add_late_event(db, *, as_of, **kwargs):
            nonlocal first_day_calls
            if as_of == days[0]:
                first_day_calls += 1
                if first_day_calls == 1:
                    record_source_change(db, days[0], "combat")
            return real_materialize(db, as_of=as_of, **kwargs)

        monkeypatch.setattr(replay, "materialize_history_as_of", add_late_event)
        result = replay.rebuild_candidate(
            connection, ruleset_id="test-late", archive_count=2,
            observation_interval_days=1,
        )
        assert result.promoted and first_day_calls == 2
        cursor.execute(
            """SELECT run.source_revision,fact.revision
               FROM historical_replay_runs AS run
               JOIN source_fact_revisions AS fact ON fact.day=%s AND fact.kind='combat'
               WHERE run.ruleset_id='test-late'""",
            (days[0],),
        )
        source_revision, fact_revision = cursor.fetchone()
        assert source_revision == fact_revision
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='legacy'")
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id='test-late'")
        cursor.execute("DELETE FROM source_fact_revisions WHERE day=%s", (days[0],))
        cursor.execute("DELETE FROM archive_import_runs WHERE day=ANY(%s)", (list(days),))
        connection.commit()


@pytest.mark.integration
def test_newly_completed_gap_day_changes_the_selected_archive_window(monkeypatch) -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    first, gap, third, fourth = (
        date(2035, 3, 1), date(2035, 3, 2), date(2035, 3, 3), date(2035, 3, 4)
    )
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO archive_import_runs(day,source_url,status) VALUES (%s,'test','completed')",
            [(day,) for day in (first, third, fourth)],
        )
        connection.commit()
        real_materialize = replay.materialize_history_as_of
        inserted = False

        def fill_gap(db, *, as_of, **kwargs):
            nonlocal inserted
            if as_of == first and not inserted:
                inserted = True
                with db.cursor() as local:
                    local.execute(
                        """INSERT INTO archive_import_runs(day,source_url,status)
                           VALUES (%s,'test','completed')""",
                        (gap,),
                    )
                record_source_change(db, gap, "everef_archive")
            return real_materialize(db, as_of=as_of, **kwargs)

        monkeypatch.setattr(replay, "materialize_history_as_of", fill_gap)
        assert replay.rebuild_candidate(
            connection, ruleset_id="test-gap", archive_count=3,
            observation_interval_days=1,
        ).promoted
        cursor.execute("SELECT selected_days FROM historical_replay_runs WHERE ruleset_id='test-gap'")
        assert tuple(cursor.fetchone()[0]) == (gap, third, fourth)
        cursor.execute("UPDATE active_history_ruleset SET ruleset_id='legacy'")
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id='test-gap'")
        cursor.execute("DELETE FROM source_fact_revisions WHERE day=%s", (gap,))
        cursor.execute(
            "DELETE FROM archive_import_runs WHERE day=ANY(%s)",
            ([first, gap, third, fourth],),
        )
        connection.commit()


@pytest.mark.integration
def test_promotion_rejects_empty_candidate_when_combat_activity_exists() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    days = (date(2035, 4, 1), date(2035, 4, 2))
    system_id = 31009871
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO wormhole_systems
               (solar_system_id,j_name,region_id,can_anchor_structures,has_npc_stations,
                residency_inference_allowed,source_name,source_version,source_url)
               VALUES (%s,'J988871',11000001,true,false,true,'test','test','test')""",
            (system_id,),
        )
        cursor.execute("SELECT ensure_liminal_monthly_partitions(%s)", (days[0],))
        cursor.execute(
            """INSERT INTO corp_system_daily(corporation_id,solar_system_id,day,kills)
               VALUES (21009871,%s,%s,1)""",
            (system_id, days[0]),
        )
        cursor.executemany(
            "INSERT INTO archive_import_runs(day,source_url,status) VALUES (%s,'test','completed')",
            [(day,) for day in days],
        )
        cursor.execute(
            """INSERT INTO historical_replay_runs
               (ruleset_id,selected_days,source_revision,checkpoint_index,status)
               VALUES ('test-empty',%s,0,1,'ready')""",
            (list(days),),
        )
        connection.commit()
        with pytest.raises(RuntimeError, match="candidate score"):
            replay.promote_candidate(connection, "test-empty", archive_count=2)
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset")
        assert cursor.fetchone()[0] == "legacy"
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id='test-empty'")
        cursor.execute("DELETE FROM corp_system_daily WHERE solar_system_id=%s", (system_id,))
        cursor.execute("DELETE FROM archive_import_runs WHERE day=ANY(%s)", (list(days),))
        cursor.execute("DELETE FROM wormhole_systems WHERE solar_system_id=%s", (system_id,))
        connection.commit()


@pytest.mark.integration
def test_rollback_pause_prevents_running_candidate_from_repromoting() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    days = (date(2035, 5, 1), date(2035, 5, 2))
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO archive_import_runs(day,source_url,status) VALUES (%s,'test','completed')",
            [(day,) for day in days],
        )
        cursor.execute(
            """INSERT INTO historical_replay_runs
               (ruleset_id,selected_days,source_revision,checkpoint_index,status)
               VALUES ('test-paused',%s,0,1,'ready')""",
            (list(days),),
        )
        cursor.execute("UPDATE active_history_ruleset SET automation_paused=true")
        connection.commit()
        with pytest.raises(RuntimeError, match="paused"):
            replay.promote_candidate(connection, "test-paused", archive_count=2)
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset")
        assert cursor.fetchone()[0] == "legacy"
        cursor.execute("UPDATE active_history_ruleset SET automation_paused=false")
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id='test-paused'")
        cursor.execute("DELETE FROM archive_import_runs WHERE day=ANY(%s)", (list(days),))
        connection.commit()
