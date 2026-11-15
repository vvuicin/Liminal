"""Resumable, locked EVE Ref foundation reconstruction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Callable
from urllib.error import HTTPError

from psycopg2.extensions import connection as Connection

from app.activity.aggregates import aggregate_day
from app.cli.run_live_ingestion import import_day
from app.evictions.materialize import refresh_structure_loss_correlations
from app.evictions.materialize_events import refresh_eviction_events
from app.history.materialize import materialize_history_as_of

HISTORICAL_FOUNDATION_LOCK_ID = 673_913_105


@dataclass(frozen=True)
class HistoricalFoundationConfig:
    lookback_days: int = 365
    observation_interval_days: int = 7
    max_calendar_span_days: int = 730
    run_key: str = "historical_residency_foundation"


@dataclass(frozen=True)
class HistoricalFoundationResult:
    run_key: str
    imported_days: int
    materialized_as_of_days: int
    completed: bool


def complete_archive_days(as_of: date, config: HistoricalFoundationConfig) -> tuple[date, ...]:
    """Return the initial calendar window before replacing missing archives."""
    if config.lookback_days < 1:
        raise ValueError("lookback_days must be positive")
    end = as_of - timedelta(days=1)
    start = end - timedelta(days=config.lookback_days - 1)
    return tuple(start + timedelta(days=offset) for offset in range(config.lookback_days))


def _calendar_days(start: date, end: date) -> tuple[date, ...]:
    return tuple(start + timedelta(days=offset) for offset in range((end - start).days + 1))


def rebuild_historical_foundation(
    connection: Connection,
    *,
    as_of: date | None = None,
    config: HistoricalFoundationConfig = HistoricalFoundationConfig(),
    import_day_fn: Callable[[Connection, set[int], date], object] = import_day,
    aggregate_day_fn: Callable[[Connection, date], object] = aggregate_day,
    materialize_fn: Callable[..., object] = materialize_history_as_of,
    resume: bool = False,
) -> HistoricalFoundationResult:
    """Import the newest available archive days, preserving uncovered gaps."""
    as_of = as_of or datetime.now(UTC).date()
    days = complete_archive_days(as_of, config)
    if config.max_calendar_span_days < config.lookback_days:
        raise ValueError("maximum calendar span must cover the requested archive count")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORICAL_FOUNDATION_LOCK_ID,))
        if not cursor.fetchone()[0]:
            raise RuntimeError("historical residency foundation is already running")
        cursor.execute("SELECT status,requested_start_day,requested_end_day FROM historical_residency_runs WHERE run_key=%s", (config.run_key,))
        existing = cursor.fetchone()
        if existing and existing[0] == "failed" and not resume:
            raise RuntimeError("historical foundation previously failed; rerun with --resume")
        if existing and existing[0] in ("running", "failed", "completed"):
            if existing[1:] != (days[0], days[-1]) and not resume:
                raise RuntimeError("historical foundation range differs; resume the original range with --as-of")
            if resume:
                days = _calendar_days(existing[1], existing[2])
        cursor.execute(
            """SELECT day FROM archive_import_runs WHERE status='completed'
                 AND day BETWEEN %s AND %s""", (days[0], days[-1]),
        )
        completed_days = {row[0] for row in cursor.fetchall()}
        cursor.execute(
            """SELECT day FROM archive_import_runs WHERE status='failed'
                 AND error LIKE 'HTTP Error 404:%%' AND day BETWEEN %s AND %s""",
            (days[0], days[-1]),
        )
        missing_days = {row[0] for row in cursor.fetchall()}
        cursor.execute(
            """INSERT INTO historical_residency_runs
               (run_key,lookback_days,requested_start_day,requested_end_day,status,started_at,completed_at,failure_summary)
               VALUES (%s,%s,%s,%s,'running',CURRENT_TIMESTAMP,NULL,NULL)
               ON CONFLICT (run_key) DO UPDATE SET lookback_days=EXCLUDED.lookback_days,
                 requested_start_day=EXCLUDED.requested_start_day,requested_end_day=EXCLUDED.requested_end_day,
                 status='running',started_at=CURRENT_TIMESTAMP,completed_at=NULL,failure_summary=NULL""",
            (config.run_key, config.lookback_days, days[0], days[-1]),
        )
        cursor.execute("SELECT solar_system_id FROM wormhole_systems")
        jspace_ids = {row[0] for row in cursor}
    connection.commit()
    try:
        for day in days:
            if day in completed_days or day in missing_days:
                continue
            try:
                import_day_fn(connection, jspace_ids, day)
            except HTTPError as error:
                if error.code != 404:
                    raise
                missing_days.add(day)
                continue
            aggregate_day_fn(connection, day)
            connection.commit()
            completed_days.add(day)
        while len(completed_days) < config.lookback_days:
            if len(days) >= config.max_calendar_span_days:
                raise RuntimeError("not enough available EVE Ref archives within the maximum calendar span")
            earlier = days[0] - timedelta(days=1)
            days = (earlier, *days)
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE historical_residency_runs SET requested_start_day=%s WHERE run_key=%s",
                    (earlier, config.run_key),
                )
            connection.commit()
            try:
                import_day_fn(connection, jspace_ids, earlier)
            except HTTPError as error:
                if error.code != 404:
                    raise
                missing_days.add(earlier)
                continue
            aggregate_day_fn(connection, earlier)
            connection.commit()
            completed_days.add(earlier)
        if len(completed_days) > config.lookback_days:
            selected_start = sorted(completed_days, reverse=True)[config.lookback_days - 1]
            days = _calendar_days(selected_start, days[-1])
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE historical_residency_runs SET requested_start_day=%s WHERE run_key=%s",
                    (selected_start, config.run_key),
                )
            connection.commit()
        materialized = 0
        for offset, observation_day in enumerate(days, start=1):
            if offset % config.observation_interval_days == 0 or observation_day == days[-1]:
                # The first pass establishes the date-specific residency score
                # used to correlate historical losses; the second persists the
                # resulting eviction conclusion into the episode.
                materialize_fn(connection, as_of=observation_day)
                refresh_structure_loss_correlations(connection)
                refresh_eviction_events(
                    connection,
                    as_of=datetime.combine(observation_day, datetime.max.time(), UTC),
                )
                materialize_fn(connection, as_of=observation_day)
                materialized += 1
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE historical_residency_runs SET status='completed',completed_at=CURRENT_TIMESTAMP,
                   failure_summary=NULL WHERE run_key=%s""",
                (config.run_key,),
            )
        connection.commit()
        return HistoricalFoundationResult(config.run_key, config.lookback_days, materialized, True)
    except Exception as exc:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE historical_residency_runs SET status='failed',failure_summary=%s
                   WHERE run_key=%s""",
                (str(exc)[:4000], config.run_key),
            )
        connection.commit()
        raise
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORICAL_FOUNDATION_LOCK_ID,))
        connection.commit()
