import os

import psycopg2
import pytest

from app.history.ruleset import current_ruleset_id
from app.setup.status import load_setup_status


@pytest.mark.integration
def test_setup_status_reports_bundled_reference_failure() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO reference_refresh_state
               (source_name,last_status,last_error)
               VALUES ('bundled','failed','Bundled reference SHA-256 mismatch')"""
        )
        connection.commit()
        status = load_setup_status(connection)
        assert status.phase == "needs_attention"
        assert "SHA-256 mismatch" in status.message
        cursor.execute("DELETE FROM reference_refresh_state WHERE source_name='bundled'")
        connection.commit()


@pytest.mark.integration
def test_setup_status_reports_fresh_running_failed_and_ready_foundation() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection:
        assert load_setup_status(connection).phase == "initializing_reference"
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO historical_residency_runs
                (run_key,lookback_days,requested_start_day,requested_end_day,status)
                VALUES ('historical_residency_foundation',365,'2025-11-14','2026-11-13','running')""")
        connection.commit()
        status = load_setup_status(connection)
        assert status.phase == "downloading_archives"
        assert status.required_days == 365
        with connection.cursor() as cursor:
            cursor.execute("UPDATE historical_residency_runs SET status='failed',failure_summary='archive unavailable' WHERE run_key='historical_residency_foundation'")
        connection.commit()
        assert load_setup_status(connection).phase == "needs_attention"
        with connection.cursor() as cursor:
            cursor.execute("UPDATE historical_residency_runs SET failure_summary='EVE Ref archive unavailable for 2026-07-13' WHERE run_key='historical_residency_foundation'")
        connection.commit()
        assert load_setup_status(connection).phase == "waiting_for_archive"
        with connection.cursor() as cursor:
            cursor.execute("UPDATE historical_residency_runs SET status='completed',completed_at=now() WHERE run_key='historical_residency_foundation'")
        connection.commit()
        assert load_setup_status(connection).phase == "ready"
        assert load_setup_status(connection).completed_days == 365
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM historical_residency_runs WHERE run_key='historical_residency_foundation'")


@pytest.mark.integration
def test_setup_status_keeps_ready_interface_while_candidate_rebuilds() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")
    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO historical_residency_runs
               (run_key,lookback_days,requested_start_day,requested_end_day,status)
               VALUES ('historical_residency_foundation',365,'2025-11-14','2026-11-13','completed')
               ON CONFLICT(run_key) DO UPDATE SET status='completed'"""
        )
        cursor.execute(
            """INSERT INTO historical_replay_runs
               (ruleset_id,selected_days,source_revision,checkpoint_index,status)
               VALUES (%s,ARRAY['2026-11-11'::date,'2026-11-12'::date,
                 '2026-11-13'::date],0,0,'running')
               ON CONFLICT(ruleset_id) DO UPDATE SET status='running'""",
            (current_ruleset_id(),),
        )
        connection.commit()
        status = load_setup_status(connection)
        assert status.phase == "ready"
        assert status.active_ruleset == "legacy"
        assert status.candidate_ruleset == current_ruleset_id()
        assert status.history_phase == "running"
        assert status.completed_checkpoints == 1
        cursor.execute("DELETE FROM historical_replay_runs WHERE ruleset_id=%s", (current_ruleset_id(),))
        cursor.execute("DELETE FROM historical_residency_runs WHERE run_key='historical_residency_foundation'")
