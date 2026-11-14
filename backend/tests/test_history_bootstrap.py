from datetime import date
from urllib.error import HTTPError

import pytest

from app.history.bootstrap import (
    HistoricalFoundationConfig,
    complete_archive_days,
    rebuild_historical_foundation,
)


def test_foundation_enumerates_exact_prior_complete_utc_days() -> None:
    config = HistoricalFoundationConfig(lookback_days=365)

    days = complete_archive_days(date(2026, 11, 14), config)

    assert len(days) == 365
    assert days[0] == date(2025, 11, 14)
    assert days[-1] == date(2026, 11, 13)


class _Cursor:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=None):
        self.connection.executed.append((" ".join(sql.split()), params))
        self.connection.last_sql = sql

    def fetchone(self):
        if "pg_try_advisory_lock" in self.connection.last_sql:
            return (self.connection.locked,)
        if "SELECT status,requested_start_day" in self.connection.last_sql:
            return None
        return (0,)

    def fetchall(self):
        return []

    def __iter__(self):
        return iter(((31000001,),))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class _Connection:
    def __init__(self, locked=True):
        self.locked = locked
        self.executed = []
        self.last_sql = ""
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return _Cursor(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_failure_is_persisted_and_prevents_completed_status(monkeypatch) -> None:
    connection = _Connection()
    config = HistoricalFoundationConfig(lookback_days=2, observation_interval_days=1)

    def fail_on_second_day(_connection, _systems, day):
        if day == date(2026, 11, 13):
            raise RuntimeError("archive unavailable")

    monkeypatch.setattr("app.history.bootstrap.refresh_structure_loss_correlations", lambda _: None)
    monkeypatch.setattr("app.history.bootstrap.refresh_eviction_events", lambda _: None)
    with pytest.raises(RuntimeError, match="archive unavailable"):
        rebuild_historical_foundation(
            connection, as_of=date(2026, 11, 14), config=config,
            import_day_fn=fail_on_second_day, aggregate_day_fn=lambda *_: None,
            materialize_fn=lambda *_args, **_kwargs: None,
        )

    statements = "\n".join(sql for sql, _ in connection.executed)
    assert "status='failed'" in statements
    assert "UPDATE historical_residency_runs SET status='completed'" not in statements
    assert connection.rollbacks == 1


def test_foundation_refuses_concurrent_lock() -> None:
    with pytest.raises(RuntimeError, match="already running"):
        rebuild_historical_foundation(
            _Connection(locked=False), as_of=date(2026, 11, 14),
            config=HistoricalFoundationConfig(lookback_days=1),
        )


def test_missing_archive_does_not_prevent_later_days_from_importing(monkeypatch) -> None:
    connection = _Connection()
    imported = []
    materialized = []
    monkeypatch.setattr("app.history.bootstrap.refresh_structure_loss_correlations", lambda _: None)
    monkeypatch.setattr("app.history.bootstrap.refresh_eviction_events", lambda *_args, **_kwargs: None)

    def import_archive(_connection, _systems, day):
        imported.append(day)
        if day == date(2026, 11, 12):
            raise HTTPError("https://data.everef.net/missing", 404, "Not Found", {}, None)

    with pytest.raises(RuntimeError, match="2026-11-12"):
        rebuild_historical_foundation(
            connection, as_of=date(2026, 11, 14),
            config=HistoricalFoundationConfig(lookback_days=3, observation_interval_days=1),
            import_day_fn=import_archive, aggregate_day_fn=lambda *_: None,
            materialize_fn=lambda _, *, as_of: materialized.append(as_of),
        )
    assert imported == [date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13)]
    assert materialized
    assert not any("UPDATE historical_residency_runs SET status='completed'" in sql for sql, _ in connection.executed)
