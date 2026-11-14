import os

import psycopg2
import pytest

from app.setup.status import load_setup_status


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
                VALUES ('setup-test',365,'2025-11-14','2026-11-13','running')""")
        connection.commit()
        status = load_setup_status(connection)
        assert status.phase == "downloading_archives"
        assert status.required_days == 365
        with connection.cursor() as cursor:
            cursor.execute("UPDATE historical_residency_runs SET status='failed',failure_summary='archive unavailable' WHERE run_key='setup-test'")
        connection.commit()
        assert load_setup_status(connection).phase == "needs_attention"
        with connection.cursor() as cursor:
            cursor.execute("UPDATE historical_residency_runs SET status='completed',completed_at=now() WHERE run_key='setup-test'")
        connection.commit()
        assert load_setup_status(connection).phase == "ready"
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM historical_residency_runs WHERE run_key='setup-test'")
