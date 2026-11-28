"""Keep integration tests away from the running application database."""

import os

import pytest
from sqlalchemy.engine import make_url


def pytest_sessionstart(session) -> None:
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        return
    test_database = make_url(test_url).database
    app_database = make_url(os.environ.get(
        "DATABASE_URL", "postgresql://liminal:liminal@db:5432/liminal"
    )).database
    if test_database in {app_database, "liminal"}:
        raise pytest.UsageError(
            "TEST_DATABASE_URL must point to a dedicated test database, "
            "never the running Liminal database"
        )
