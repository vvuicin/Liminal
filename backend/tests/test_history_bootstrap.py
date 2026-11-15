from datetime import date, timedelta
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


def _available(end: date, count: int, excluded=()) -> tuple[date, ...]:
    selected = []
    day = end
    while len(selected) < count:
        if day not in excluded:
            selected.append(day)
        day -= timedelta(days=1)
    return tuple(reversed(selected))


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
            return self.connection.existing
        return (0,)

    def fetchall(self):
        if "SELECT DISTINCT config_version" in self.connection.last_sql:
            return [(version,) for version in self.connection.stale_versions]
        if "status='completed'" in self.connection.last_sql:
            return [(day,) for day in self.connection.completed_days]
        if "status='failed'" in self.connection.last_sql:
            return [(day,) for day in self.connection.missing_days]
        return []

    def __iter__(self):
        return iter(((31000001,),))

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


class _Connection:
    def __init__(self, locked=True, existing=None, completed_days=(), missing_days=(), stale_versions=()):
        self.locked = locked
        self.existing = existing
        self.completed_days = completed_days
        self.missing_days = missing_days
        self.stale_versions = stale_versions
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

    monkeypatch.setattr("app.history.bootstrap.refresh_structure_loss_correlations", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.history.bootstrap.refresh_eviction_events", lambda _: None)
    with pytest.raises(RuntimeError, match="archive unavailable"):
        rebuild_historical_foundation(
            connection, as_of=date(2026, 11, 14), config=config,
            import_day_fn=fail_on_second_day, aggregate_day_fn=lambda *_: None,
            materialize_fn=lambda *_args, **_kwargs: None,
            archive_days_fn=_available,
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
            archive_days_fn=_available,
        )


def test_missing_archive_is_replaced_by_next_older_available_day(monkeypatch) -> None:
    connection = _Connection()
    imported = []
    aggregated = []
    materialized = []
    monkeypatch.setattr("app.history.bootstrap.refresh_structure_loss_correlations", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.history.bootstrap.refresh_eviction_events", lambda *_args, **_kwargs: None)

    def import_archive(_connection, _systems, day):
        imported.append(day)
        if day == date(2026, 11, 12):
            raise HTTPError("https://data.everef.net/missing", 404, "Not Found", {}, None)

    result = rebuild_historical_foundation(
        connection, as_of=date(2026, 11, 14),
        config=HistoricalFoundationConfig(lookback_days=3, observation_interval_days=1),
        import_day_fn=import_archive, aggregate_day_fn=lambda _, day: aggregated.append(day),
        materialize_fn=lambda _, *, as_of: materialized.append(as_of),
        archive_days_fn=_available,
    )
    assert imported == [date(2026, 11, 11), date(2026, 11, 12), date(2026, 11, 13), date(2026, 11, 10)]
    assert date(2026, 11, 12) not in aggregated
    assert result.imported_days == 3
    assert result.completed
    assert materialized
    assert any("UPDATE historical_residency_runs SET status='completed'" in sql for sql, _ in connection.executed)
    assert any("INSERT INTO historical_replay_runs" in sql for sql, _ in connection.executed)
    assert any("UPDATE active_history_ruleset SET ruleset_id=" in sql for sql, _ in connection.executed)


def test_resume_skips_known_missing_day_and_extends_saved_range(monkeypatch) -> None:
    connection = _Connection(
        existing=("failed", date(2026, 11, 11), date(2026, 11, 13)),
        completed_days=(date(2026, 11, 11), date(2026, 11, 13)),
        missing_days=(date(2026, 11, 12),),
        stale_versions=("corp-residency-v9",),
    )
    imported = []
    monkeypatch.setattr("app.history.bootstrap.refresh_structure_loss_correlations", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.history.bootstrap.refresh_eviction_events", lambda *_args, **_kwargs: None)

    result = rebuild_historical_foundation(
        connection, as_of=date(2026, 11, 14), resume=True,
        config=HistoricalFoundationConfig(lookback_days=3, observation_interval_days=1),
        import_day_fn=lambda _, _systems, day: imported.append(day),
        aggregate_day_fn=lambda *_: None,
        materialize_fn=lambda *_args, **_kwargs: None,
        archive_days_fn=lambda _end, _count, _excluded=():
            (date(2026, 11, 10), date(2026, 11, 11), date(2026, 11, 13)),
    )

    assert result.completed
    assert imported == [date(2026, 11, 10)]
    assert any("DELETE FROM residency_observations WHERE config_version" in sql
               for sql, _ in connection.executed)
    assert any("DELETE FROM residency_history WHERE config_version" in sql
               for sql, _ in connection.executed)
    assert any("corp-residency-v9" in params[0] for sql, params in connection.executed
               if "DELETE FROM residency_history WHERE config_version" in sql)
    assert any("requested_start_day=%s" in sql and params[0] == date(2026, 11, 10)
               for sql, params in connection.executed if params)


def test_foundation_fails_instead_of_claiming_coverage_when_source_has_too_few_archives() -> None:
    connection = _Connection()

    def missing_archive(_connection, _systems, _day):
        raise HTTPError("https://data.everef.net/missing", 404, "Not Found", {}, None)

    def exhausted(end, count, excluded=()):
        if excluded:
            raise RuntimeError("EVE Ref lists fewer than 2 available archives")
        return _available(end, count)

    with pytest.raises(RuntimeError, match="fewer than 2 available archives"):
        rebuild_historical_foundation(
            connection, as_of=date(2026, 11, 14),
            config=HistoricalFoundationConfig(lookback_days=2),
            import_day_fn=missing_archive, aggregate_day_fn=lambda *_: None,
            materialize_fn=lambda *_args, **_kwargs: None,
            archive_days_fn=exhausted,
        )
    assert not any("UPDATE historical_residency_runs SET status='completed'" in sql
                   for sql, _ in connection.executed)
