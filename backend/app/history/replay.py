"""Build a resumable candidate and switch public history after source checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

from psycopg2.extensions import connection as Connection

from app.evictions.materialize import refresh_structure_loss_correlations
from app.evictions.materialize_events import refresh_eviction_events
from app.history.materialize import materialize_history_as_of
from app.history.prune import prune_history_window
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID

HISTORY_REPLAY_LOCK_ID = 673_913_107
DERIVED_TABLES = (
    "eviction_assessments", "eviction_event_structure_losses", "eviction_events",
    "structure_loss_correlations", "residency_observations", "residency_history",
    "corp_residency_scores", "character_home_scores",
)


@dataclass(frozen=True)
class ReplayResult:
    ruleset_id: str
    completed_checkpoints: int
    promoted: bool
    skipped: bool = False


def _source_snapshot(connection: Connection, archive_count: int) -> tuple[tuple[date, ...], int]:
    if archive_count < 1:
        raise ValueError("archive_count must be positive")
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT day FROM archive_import_runs WHERE status='completed'
               ORDER BY day DESC LIMIT %s""",
            (archive_count,),
        )
        days = tuple(sorted(row[0] for row in cursor.fetchall()))
        if len(days) != archive_count:
            raise RuntimeError(f"fewer than {archive_count} completed archives")
        cursor.execute(
            """SELECT COALESCE(max(revision),0) FROM source_fact_revisions
               WHERE day BETWEEN %s AND %s""",
            (days[0], days[-1]),
        )
        revision = cursor.fetchone()[0]
    return days, revision


def _checkpoints(days: tuple[date, ...], interval: int) -> tuple[date, ...]:
    if interval < 1:
        raise ValueError("observation_interval_days must be positive")
    return tuple(
        day for index, day in enumerate(days, start=1)
        if index % interval == 0 or index == len(days)
    )


def _clear_candidate(connection: Connection, ruleset_id: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        if cursor.fetchone()[0] == ruleset_id:
            raise RuntimeError("cannot reset the active ruleset")
        for table in DERIVED_TABLES:
            cursor.execute(f"DELETE FROM {table} WHERE ruleset_id=%s", (ruleset_id,))


def _run_checkpoint(connection: Connection, *, ruleset_id: str, day: date) -> None:
    cutoff = datetime.combine(day, time.max, UTC)
    materialize_history_as_of(connection, as_of=day, ruleset_id=ruleset_id, commit=False)
    from app.residency.episode_store import uses_episode_model
    if uses_episode_model(connection, ruleset_id):
        return  # V12 computes residency, campaigns and their outcomes together.
    refresh_structure_loss_correlations(
        connection, as_of=cutoff, ruleset_id=ruleset_id, commit=False
    )
    refresh_eviction_events(
        connection, as_of=cutoff, ruleset_id=ruleset_id, commit=False
    )
    materialize_history_as_of(connection, as_of=day, ruleset_id=ruleset_id, commit=False)


def promote_candidate(
    connection: Connection, ruleset_id: str, *, archive_count: int = 365
) -> None:
    """Validate the source under the handoff lock and change one public pointer."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
            cursor.execute(
                """SELECT ruleset_id,automation_paused FROM active_history_ruleset
                   WHERE singleton=true FOR UPDATE"""
            )
            previous_active, paused = cursor.fetchone()
            if paused:
                raise RuntimeError("automatic history promotion is paused")
            cursor.execute(
                """SELECT selected_days,source_revision,status,checkpoint_index
                   FROM historical_replay_runs WHERE ruleset_id=%s FOR UPDATE""",
                (ruleset_id,),
            )
            row = cursor.fetchone()
            if row is None or row[2] != "ready" or row[3] < 0:
                raise RuntimeError("candidate is not ready for promotion")
            selected_days, revision = _source_snapshot(connection, archive_count)
            if tuple(row[0]) != selected_days or row[1] != revision:
                raise RuntimeError("source changed before history promotion")
            cursor.execute(
                """SELECT EXISTS(SELECT 1 FROM corp_system_daily
                   WHERE day BETWEEN %s AND %s)""",
                (selected_days[0], selected_days[-1]),
            )
            has_activity = cursor.fetchone()[0]
            if has_activity:
                cursor.execute(
                    "SELECT EXISTS(SELECT 1 FROM corp_residency_scores WHERE ruleset_id=%s)",
                    (ruleset_id,),
                )
                if not cursor.fetchone()[0]:
                    raise RuntimeError("candidate score snapshot is empty despite source activity")
            prune_history_window(connection, selected_days[0], ruleset_id, commit=False)
            cursor.execute(
                """UPDATE active_history_ruleset SET ruleset_id=%s,
                     previous_ruleset_id=%s,
                     promoted_at=clock_timestamp(),automation_paused=false
                   WHERE singleton=true""",
                (ruleset_id, previous_active),
            )
            cursor.execute(
                """UPDATE historical_replay_runs SET status='promoted',
                     finished_at=clock_timestamp(),failure_summary=NULL
                   WHERE ruleset_id=%s""",
                (ruleset_id,),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def rebuild_candidate(
    connection: Connection, *, ruleset_id: str, resume: bool = True,
    archive_count: int = 365, observation_interval_days: int = 7,
    max_catchup_restarts: int = 3,
) -> ReplayResult:
    """Replay completed available days; restart if source facts change mid-run."""
    if not ruleset_id or len(ruleset_id) > 128:
        raise ValueError("invalid ruleset id")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        if not cursor.fetchone()[0]:
            raise RuntimeError("history replay is already running")
    connection.commit()
    try:
        for restart in range(max_catchup_restarts + 1):
            with connection.cursor() as cursor:
                cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
                if cursor.fetchone()[0] == ruleset_id:
                    return ReplayResult(ruleset_id, 0, False, skipped=True)
            days, revision = _source_snapshot(connection, archive_count)
            checkpoints = _checkpoints(days, observation_interval_days)
            with connection.cursor() as cursor:
                cursor.execute(
                    """SELECT selected_days,source_revision,checkpoint_index,status
                       FROM historical_replay_runs WHERE ruleset_id=%s""",
                    (ruleset_id,),
                )
                existing = cursor.fetchone()
                reusable = bool(
                    resume and existing and tuple(existing[0]) == days
                    and existing[1] == revision and existing[3] in ('running','failed','ready')
                )
                if reusable:
                    start_index = existing[2] + 1
                    cursor.execute(
                        """UPDATE historical_replay_runs SET status='running',
                             failure_summary=NULL WHERE ruleset_id=%s""",
                        (ruleset_id,),
                    )
                else:
                    _clear_candidate(connection, ruleset_id)
                    cursor.execute(
                        """INSERT INTO historical_replay_runs
                           (ruleset_id,selected_days,source_revision,checkpoint_index,status,
                            started_at,finished_at,failure_summary)
                           VALUES (%s,%s,%s,-1,'running',clock_timestamp(),NULL,NULL)
                           ON CONFLICT(ruleset_id) DO UPDATE SET
                             selected_days=EXCLUDED.selected_days,
                             source_revision=EXCLUDED.source_revision,
                             checkpoint_index=-1,status='running',
                             started_at=clock_timestamp(),finished_at=NULL,
                             failure_summary=NULL""",
                        (ruleset_id, list(days), revision),
                    )
                    start_index = 0
            connection.commit()
            try:
                for index in range(start_index, len(checkpoints)):
                    _run_checkpoint(connection, ruleset_id=ruleset_id, day=checkpoints[index])
                    with connection.cursor() as cursor:
                        cursor.execute(
                            """UPDATE historical_replay_runs SET checkpoint_index=%s
                               WHERE ruleset_id=%s""",
                            (index, ruleset_id),
                        )
                    connection.commit()
            except Exception as error:
                connection.rollback()
                with connection.cursor() as cursor:
                    cursor.execute(
                        """UPDATE historical_replay_runs SET status='failed',
                             failure_summary=%s WHERE ruleset_id=%s""",
                        (str(error)[:4000], ruleset_id),
                    )
                connection.commit()
                raise
            if _source_snapshot(connection, archive_count) != (days, revision):
                if restart == max_catchup_restarts:
                    raise RuntimeError("source kept changing during historical replay")
                continue
            with connection.cursor() as cursor:
                cursor.execute(
                    """UPDATE historical_replay_runs SET status='ready',
                         finished_at=clock_timestamp() WHERE ruleset_id=%s""",
                    (ruleset_id,),
                )
            connection.commit()
            try:
                promote_candidate(connection, ruleset_id, archive_count=archive_count)
            except RuntimeError as error:
                if "source changed" in str(error) and restart < max_catchup_restarts:
                    continue
                raise
            return ReplayResult(ruleset_id, len(checkpoints), True)
        raise RuntimeError("historical replay did not converge")
    except Exception as error:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(
                """UPDATE historical_replay_runs SET status='failed',failure_summary=%s
                   WHERE ruleset_id=%s AND status<>'promoted'""",
                (str(error)[:4000], ruleset_id),
            )
        connection.commit()
        raise
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        connection.commit()


def rollback_ruleset(connection: Connection, ruleset_id: str) -> None:
    """Restore the immediately preceding public projection and pause promotion."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute(
            """SELECT ruleset_id,previous_ruleset_id FROM active_history_ruleset
               WHERE singleton=true FOR UPDATE"""
        )
        active, previous = cursor.fetchone()
        if ruleset_id != previous:
            raise ValueError("ruleset is not the previous public version")
        cursor.execute(
            """UPDATE active_history_ruleset SET ruleset_id=%s,
                 previous_ruleset_id=%s,automation_paused=true,
                 promoted_at=clock_timestamp()
               WHERE singleton=true""",
            (ruleset_id, active),
        )
    connection.commit()


def retire_obsolete_rulesets(
    connection: Connection, *, target_ruleset_id: str
) -> tuple[str, ...]:
    """Keep the active, one rollback version, and current candidate projections."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORY_REPLAY_LOCK_ID,))
            if not cursor.fetchone()[0]:
                connection.rollback()
                return ()
        connection.commit()
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT ruleset_id,previous_ruleset_id FROM active_history_ruleset
                   WHERE singleton=true"""
            )
            active, previous = cursor.fetchone()
            protected = {active, previous, target_ruleset_id}
            cursor.execute(
                "SELECT DISTINCT ruleset_id FROM ("
                + " UNION ALL ".join(
                    f"SELECT ruleset_id FROM {table}" for table in DERIVED_TABLES
                )
                + " UNION ALL SELECT ruleset_id FROM historical_replay_runs) AS known"
            )
            obsolete = tuple(sorted(row[0] for row in cursor.fetchall() if row[0] not in protected))
            if not obsolete:
                connection.commit()
                return ()
            for table in DERIVED_TABLES:
                cursor.execute(
                    f"DELETE FROM {table} WHERE ruleset_id = ANY(%s)",
                    (list(obsolete),),
                )
            # A retired candidate must never resume from a checkpoint whose
            # projection rows were just removed.
            cursor.execute(
                "DELETE FROM historical_replay_runs WHERE ruleset_id = ANY(%s)",
                (list(obsolete),),
            )
        connection.commit()
        return obsolete
    except Exception:
        connection.rollback()
        raise
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        connection.commit()
