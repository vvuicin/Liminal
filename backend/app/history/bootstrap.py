"""Resumable, locked EVE Ref foundation reconstruction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Callable, Collection
from urllib.error import HTTPError

from psycopg2.extensions import connection as Connection

from app.activity.aggregates import aggregate_day
from app.cli.run_live_ingestion import import_day
from app.evictions.materialize import refresh_structure_loss_correlations
from app.evictions.materialize_events import refresh_eviction_events
from app.history.character_scoring import DEFAULT_CHARACTER_HISTORY_CONFIG
from app.history.daily_coverage import available_daily_history_days
from app.history.materialize import materialize_history_as_of
from app.history.ruleset import current_ruleset_id
from app.residency.scoring import DEFAULT_RESIDENCY_CONFIG

HISTORICAL_FOUNDATION_LOCK_ID = 673_913_105


@dataclass(frozen=True)
class HistoricalFoundationConfig:
    lookback_days: int = 365
    observation_interval_days: int = 7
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
    archive_days_fn: Callable[[date, int, Collection[date]], tuple[date, ...]] = available_daily_history_days,
    resume: bool = False,
) -> HistoricalFoundationResult:
    """Import the newest available archive days, preserving uncovered gaps."""
    as_of = as_of or datetime.now(UTC).date()
    days = complete_archive_days(as_of, config)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORICAL_FOUNDATION_LOCK_ID,))
        if not cursor.fetchone()[0]:
            raise RuntimeError("historical residency foundation is already running")
        cursor.execute("SELECT status,requested_start_day,requested_end_day FROM historical_residency_runs WHERE run_key=%s", (config.run_key,))
        existing = cursor.fetchone()
        if existing is None:
            # Search stays gated until this first build finishes, so establish
            # the final rule namespace now and avoid replaying the year twice.
            cursor.execute(
                """UPDATE active_history_ruleset SET ruleset_id=%s,
                     automation_paused=false WHERE singleton=true""",
                (current_ruleset_id(),),
            )
        if existing and existing[0] == "failed" and not resume:
            raise RuntimeError("historical foundation previously failed; rerun with --resume")
        if existing and existing[0] in ("running", "failed", "completed"):
            if existing[1:] != (days[0], days[-1]) and not resume:
                raise RuntimeError("historical foundation range differs; resume the original range with --as-of")
            if resume:
                days = _calendar_days(existing[1], existing[2])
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
        excluded: set[date] = set()
        completed_days: set[date] = set()
        while True:
            selected = archive_days_fn(days[-1], config.lookback_days, excluded)
            if (len(selected) != config.lookback_days or tuple(sorted(set(selected))) != selected
                    or selected[-1] > days[-1] or any(day in excluded for day in selected)):
                raise ValueError("EVE Ref archive index returned an invalid selection")
            days = _calendar_days(selected[0], days[-1])
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE historical_residency_runs SET requested_start_day=%s WHERE run_key=%s",
                    (days[0], config.run_key),
                )
                cursor.execute(
                    """SELECT day FROM archive_import_runs WHERE status='completed'
                         AND day BETWEEN %s AND %s""", (days[0], days[-1]),
                )
                completed_days.update(row[0] for row in cursor.fetchall())
            connection.commit()
            missing_this_pass = False
            for day in selected:
                if day in completed_days:
                    continue
                try:
                    import_day_fn(connection, jspace_ids, day)
                except HTTPError as error:
                    if error.code != 404:
                        raise
                    excluded.add(day)
                    missing_this_pass = True
                    continue
                aggregate_day_fn(connection, day)
                connection.commit()
                completed_days.add(day)
            if not missing_this_pass:
                break
        # A failed or interrupted run may already have written later episodes.
        # Replay must begin from a clean lineage or early dates can move an
        # existing episode's last-observed timestamp backwards.
        versions = {DEFAULT_RESIDENCY_CONFIG.version, DEFAULT_CHARACTER_HISTORY_CONFIG.version}
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT DISTINCT config_version FROM residency_observations
                     WHERE observed_at::date BETWEEN %s AND %s
                       AND ruleset_id=(SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true)""",
                (days[0], days[-1]),
            )
            versions.update(row[0] for row in cursor.fetchall())
            lineage = sorted(versions)
            cursor.execute(
                """DELETE FROM residency_observations WHERE config_version = ANY(%s)
                   AND ruleset_id=(SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true)""",
                (lineage,),
            )
            cursor.execute(
                """DELETE FROM residency_history WHERE config_version = ANY(%s)
                   AND ruleset_id=(SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true)""",
                (lineage,),
            )
        connection.commit()
        materialized = 0
        for offset, observation_day in enumerate(days, start=1):
            if offset % config.observation_interval_days == 0 or observation_day == days[-1]:
                # The first pass establishes the date-specific residency score
                # used to correlate historical losses; the second persists the
                # resulting eviction conclusion into the episode.
                materialize_fn(connection, as_of=observation_day)
                refresh_structure_loss_correlations(
                    connection,
                    as_of=datetime.combine(observation_day, datetime.max.time(), UTC),
                )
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
            # The first build is already public; register it so it can be
            # selected as the one-step rollback target after a later rebuild.
            cursor.execute(
                "SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true"
            )
            initial_ruleset = cursor.fetchone()[0]
            cursor.execute(
                """SELECT COALESCE(max(revision),0) FROM source_fact_revisions
                   WHERE day BETWEEN %s AND %s""",
                (selected[0], selected[-1]),
            )
            source_revision = cursor.fetchone()[0]
            cursor.execute(
                """INSERT INTO historical_replay_runs
                   (ruleset_id,selected_days,source_revision,checkpoint_index,status,
                    finished_at)
                   VALUES (%s,%s,%s,%s,'promoted',clock_timestamp())
                   ON CONFLICT(ruleset_id) DO UPDATE SET
                     selected_days=EXCLUDED.selected_days,
                     source_revision=EXCLUDED.source_revision,
                     checkpoint_index=EXCLUDED.checkpoint_index,
                     status='promoted',finished_at=clock_timestamp(),
                     failure_summary=NULL""",
                (initial_ruleset, list(selected), source_revision, materialized - 1),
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
