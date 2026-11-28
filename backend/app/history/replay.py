"""Build a resumable candidate and switch public history after source checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from itertools import groupby

from psycopg2.extensions import connection as Connection

from app.history.materialize import materialize_history_as_of
from app.history.prune import prune_history_window
from app.history.ruleset import target_ruleset_id as get_target_ruleset_id
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID

HISTORY_REPLAY_LOCK_ID = 673_913_107

DERIVED_TABLES = (
    "structure_loss_correlations", "residency_observations", "residency_history",
    "corp_residency_scores", "character_home_scores", "residency_boundary_state", "character_residency_boundary",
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
               WHERE day <= %s""",
            (days[-1],),
        )
        revision = cursor.fetchone()[0]
    return days, revision


def _checkpoints(days: tuple[date, ...], interval: int) -> tuple[date, ...]:
    if interval < 1:
        raise ValueError("observation_interval_days must be positive")
    # Calendar buckets give an unchanged prefix when a new archive extends the
    # interval or replaces the trailing partial week.
    return tuple(list(group)[-1] for _, group in groupby(
        days, key=lambda day: (day.toordinal() - 1) // interval
    ))


def _clear_candidate(connection: Connection, ruleset_id: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
        if cursor.fetchone()[0] == ruleset_id:
            raise RuntimeError("cannot reset the active ruleset")
        for table in DERIVED_TABLES:
            cursor.execute(f"DELETE FROM {table} WHERE ruleset_id=%s", (ruleset_id,))


def _run_checkpoint(connection: Connection, *, ruleset_id: str, day: date) -> None:
    materialize_history_as_of(connection, as_of=day, ruleset_id=ruleset_id, commit=False, lock_source=False)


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
            cursor.execute("""SELECT checkpoint_days, (SELECT count(*) FROM historical_replay_checkpoints
                                      WHERE ruleset_id=%s)
                              FROM historical_replay_runs WHERE ruleset_id=%s""", (ruleset_id, ruleset_id))
            schedule, snapshots = cursor.fetchone()
            if schedule and (row[3] + 1 != len(schedule) or snapshots != len(schedule)):
                raise RuntimeError("candidate checkpoints are incomplete")
            prune_history_window(connection, selected_days[0], ruleset_id, commit=False)
            cursor.execute("DELETE FROM historical_replay_checkpoints WHERE ruleset_id=%s", (ruleset_id,))
            cursor.execute(
                """UPDATE active_history_ruleset SET ruleset_id=%s,
                     previous_ruleset_id=%s,
                     promoted_at=clock_timestamp(),automation_paused=false
                   WHERE singleton=true""",
                (ruleset_id, previous_active),
            )
            cursor.execute(
                """UPDATE historical_replay_runs SET status='promoted',
                     finished_at=clock_timestamp(),updated_at=clock_timestamp(),failure_summary=NULL
                   WHERE ruleset_id=%s""",
                (ruleset_id,),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _remember_checkpoint(connection, ruleset_id, day):
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO historical_replay_checkpoints(ruleset_id,day,open_history,boundary_state,character_boundary_state)
            VALUES (%s,%s,
                COALESCE((SELECT jsonb_agg(to_jsonb(h)) FROM residency_history h
                          WHERE h.ruleset_id=%s AND h.valid_to IS NULL),'[]'),
                COALESCE((SELECT jsonb_agg(to_jsonb(b)) FROM residency_boundary_state b
                          WHERE b.ruleset_id=%s),'[]'),
                COALESCE((SELECT jsonb_agg(to_jsonb(b)) FROM character_residency_boundary b
                          WHERE b.ruleset_id=%s),'[]'))
        """, (ruleset_id, day, ruleset_id, ruleset_id,ruleset_id))


def _rewind_checkpoint(connection, ruleset_id, previous, cutoff):
    with connection.cursor() as cursor:
        cursor.execute("""
            DELETE FROM residency_observations WHERE ruleset_id=%s AND observed_at >= %s::date
        """, (ruleset_id, cutoff))
        cursor.execute("""
            DELETE FROM residency_history WHERE ruleset_id=%s AND
                (valid_to IS NULL OR valid_from >= %s::date OR last_evaluated_covered_day >= %s)
        """, (ruleset_id, cutoff, cutoff))
        cursor.execute("DELETE FROM residency_boundary_state WHERE ruleset_id=%s", (ruleset_id,))
        cursor.execute("DELETE FROM character_residency_boundary WHERE ruleset_id=%s", (ruleset_id,))
        cursor.execute("""
            INSERT INTO residency_history
            SELECT h.* FROM historical_replay_checkpoints c,
                jsonb_populate_recordset(NULL::residency_history,c.open_history) h
            WHERE c.ruleset_id=%s AND c.day=%s
        """, (ruleset_id, previous))
        cursor.execute("""
            INSERT INTO residency_boundary_state
            SELECT b.* FROM historical_replay_checkpoints c,
                jsonb_populate_recordset(NULL::residency_boundary_state,c.boundary_state) b
            WHERE c.ruleset_id=%s AND c.day=%s
        """, (ruleset_id, previous))
        cursor.execute("DELETE FROM historical_replay_checkpoints WHERE ruleset_id=%s AND day>%s",
                       (ruleset_id, previous))
        cursor.execute("""INSERT INTO character_residency_boundary
            SELECT b.* FROM historical_replay_checkpoints c,
                jsonb_populate_recordset(NULL::character_residency_boundary,c.character_boundary_state) b
            WHERE c.ruleset_id=%s AND c.day=%s""",(ruleset_id,previous))


def _prepare_checkpoints(connection, ruleset_id, days, revision, checkpoints, *, resume):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT selected_days,source_revision,checkpoint_index,status,checkpoint_days
            FROM historical_replay_runs WHERE ruleset_id=%s FOR UPDATE
        """, (ruleset_id,))
        existing = cursor.fetchone()
        safe = 0
        if resume and existing and existing[4] and existing[3] in ('running','failed','ready'):
            old_days, old_revision, old_index, _, old_schedule = existing
            changed_day = None
            if revision != old_revision:
                cursor.execute("""
                    SELECT min(day) FROM source_fact_revisions WHERE revision > %s AND day <= %s
                """, (old_revision, days[-1]))
                changed_day = cursor.fetchone()[0]
                if changed_day is None:
                    # A revision or its entire date was removed. Rebuild conservatively.
                    changed_day = min(days[0], old_days[0])
            if revision == old_revision and tuple(old_days) == days and tuple(old_schedule) == checkpoints:
                return old_index + 1
            for old_day, new_day in zip(old_schedule[:old_index + 1], checkpoints):
                if old_day != new_day or (changed_day is not None and new_day >= changed_day):
                    break
                safe += 1
            if safe == len(checkpoints) and old_index >= safe:
                safe -= 1  # Recreate the final score snapshot if the target window shrank.
            if safe and safe <= old_index:
                _rewind_checkpoint(connection, ruleset_id, checkpoints[safe - 1], old_schedule[safe])
        if not safe:
            _clear_candidate(connection, ruleset_id)
            cursor.execute("DELETE FROM historical_replay_checkpoints WHERE ruleset_id=%s", (ruleset_id,))
        cursor.execute("""
            INSERT INTO historical_replay_runs
                (ruleset_id,selected_days,source_revision,checkpoint_index,checkpoint_days,status)
            VALUES (%s,%s,%s,%s,%s,'running')
            ON CONFLICT(ruleset_id) DO UPDATE SET selected_days=EXCLUDED.selected_days,
                source_revision=EXCLUDED.source_revision,checkpoint_index=EXCLUDED.checkpoint_index,
                checkpoint_days=EXCLUDED.checkpoint_days,status='running',finished_at=NULL,
                updated_at=clock_timestamp(),failure_summary=NULL,pause_reason=NULL
        """, (ruleset_id, list(days), revision, safe - 1, list(checkpoints)))
    return safe


def _pause_replay(connection, ruleset_id, reason):
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE historical_replay_runs SET status='running',pause_reason=%s,updated_at=clock_timestamp()
            WHERE ruleset_id=%s AND status<>'promoted'
        """, (reason, ruleset_id))
    connection.commit()


def rebuild_candidate(
    connection: Connection, *, ruleset_id: str, resume: bool = True,
    archive_count: int = 365, observation_interval_days: int = 7,
    max_checkpoints: int | None = None, verify_target: bool = False,
    promote_when_ready: bool = True,
) -> ReplayResult:
    """Build only invalidated checkpoints against a verified source snapshot."""
    if not ruleset_id or len(ruleset_id) > 128:
        raise ValueError("invalid ruleset id")
    if max_checkpoints is not None and max_checkpoints < 1:
        raise ValueError("checkpoint budget must be positive")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        if not cursor.fetchone()[0]:
            raise RuntimeError("history replay is already running")
    connection.commit()
    completed = 0
    remaining = max_checkpoints
    changes = 0
    last_snapshot = None
    try:
        while True:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
                cursor.execute("SELECT ruleset_id FROM active_history_ruleset WHERE singleton=true")
                if cursor.fetchone()[0] == ruleset_id:
                    connection.commit()
                    return ReplayResult(ruleset_id, 0, False, skipped=True)
            if verify_target and get_target_ruleset_id(connection) != ruleset_id:
                _pause_replay(connection, ruleset_id, "The scoring reference changed")
                return ReplayResult(ruleset_id, completed, False)
            snapshot = _source_snapshot(connection, archive_count)
            days, revision = snapshot
            checkpoints = _checkpoints(days, observation_interval_days)
            if remaining is None:
                remaining = len(checkpoints) + 1
            if last_snapshot is not None and snapshot != last_snapshot:
                changes += 1
                if changes > 1:
                    _pause_replay(connection, ruleset_id, "Sources changed again; waiting to verify checkpoint inputs")
                    return ReplayResult(ruleset_id, completed, False)
            last_snapshot = snapshot
            completed = _prepare_checkpoints(connection, ruleset_id, days, revision, checkpoints, resume=resume)
            resume = True
            if _pending_aggregates(connection, days[0], days[-1]):
                _pause_replay(connection, ruleset_id, "Waiting for late combat aggregates")
                return ReplayResult(ruleset_id, completed, False)
            if completed == len(checkpoints):
                with connection.cursor() as cursor:
                    cursor.execute("""UPDATE historical_replay_runs SET status='ready',pause_reason=NULL,
                        finished_at=clock_timestamp(),updated_at=clock_timestamp() WHERE ruleset_id=%s""",
                        (ruleset_id,))
                # The same transaction holds the handoff lock from the snapshot
                # comparison through promotion and rollback-pointer publication.
                if not promote_when_ready:
                    connection.commit()
                    return ReplayResult(ruleset_id,completed,False)
                promote_candidate(connection, ruleset_id, archive_count=archive_count)
                return ReplayResult(ruleset_id, completed, True)
            if remaining == 0:
                connection.commit()
                return ReplayResult(ruleset_id, completed, False)
            day = checkpoints[completed]
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE historical_replay_runs SET status='running',updated_at=clock_timestamp()
                    WHERE ruleset_id=%s""", (ruleset_id,))
            connection.commit()

            # The candidate has its own namespace. Let ingestion commit while
            # this checkpoint computes, then verify the source under the lock
            # before publishing any of the candidate writes.
            _run_checkpoint(connection, ruleset_id=ruleset_id, day=day)
            remaining -= 1
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
            if (_source_snapshot(connection, archive_count) != snapshot
                    or (verify_target and get_target_ruleset_id(connection) != ruleset_id)):
                connection.rollback()
                _pause_replay(connection, ruleset_id, "Source evidence changed during a checkpoint")
                continue
            _remember_checkpoint(connection, ruleset_id, day)
            with connection.cursor() as cursor:
                cursor.execute("""UPDATE historical_replay_runs SET status='running',checkpoint_index=%s,
                    updated_at=clock_timestamp(),failure_summary=NULL,pause_reason=NULL
                    WHERE ruleset_id=%s""", (completed, ruleset_id))
            connection.commit()
            completed += 1
    except Exception as error:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE historical_replay_runs SET status='failed',
                updated_at=clock_timestamp(),failure_summary=%s
                WHERE ruleset_id=%s AND status<>'promoted'""", (str(error)[:4000], ruleset_id))
            if not cursor.rowcount and last_snapshot is not None:
                days, revision = last_snapshot
                cursor.execute("""INSERT INTO historical_replay_runs
                    (ruleset_id,selected_days,source_revision,status,failure_summary)
                    VALUES (%s,%s,%s,'failed',%s) ON CONFLICT DO NOTHING""",
                    (ruleset_id, list(days), revision, str(error)[:4000]))
        connection.commit()
        raise
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (HISTORY_REPLAY_LOCK_ID,))
        connection.commit()


def _pending_aggregates(connection, first, through):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT EXISTS (
                SELECT 1 FROM source_fact_revisions combat
                LEFT JOIN source_fact_revisions aggregates
                  ON aggregates.day=combat.day AND aggregates.kind='daily_aggregates'
                WHERE combat.kind='combat' AND combat.day BETWEEN %s AND %s
                  AND combat.revision > COALESCE(aggregates.revision,0)
                  AND EXISTS (SELECT 1 FROM killmails k WHERE k.occurred_at >= (combat.day::timestamp AT TIME ZONE 'UTC')
                       AND k.occurred_at < ((combat.day + 1)::timestamp AT TIME ZONE 'UTC'))
            )
        """, (first, through))
        return cursor.fetchone()[0]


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
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
            cursor.execute(
                """SELECT ruleset_id,previous_ruleset_id FROM active_history_ruleset
                   WHERE singleton=true"""
            )
            active, previous = cursor.fetchone()
            protected = {active, previous, target_ruleset_id, get_target_ruleset_id(connection)}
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
