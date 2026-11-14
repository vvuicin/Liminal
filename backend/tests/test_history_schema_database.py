import os

import psycopg2
import pytest


@pytest.mark.integration
def test_history_schema_preserves_queryable_episodes_without_raw_combat_foreign_keys() -> None:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required")

    with psycopg2.connect(url) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('residency_observations')")
        assert cursor.fetchone()[0] == "residency_observations"
        cursor.execute("SELECT to_regclass('historical_residency_runs')")
        assert cursor.fetchone()[0] == "historical_residency_runs"
        cursor.execute(
            """SELECT count(*) FROM information_schema.table_constraints
               WHERE constraint_type='FOREIGN KEY'
                 AND table_name IN ('residency_history','residency_observations')
                 AND constraint_name ILIKE '%killmail%'"""
        )
        assert cursor.fetchone()[0] == 0
