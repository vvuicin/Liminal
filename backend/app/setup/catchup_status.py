"""Report independent source-backed freshness without changing readiness."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from app.history.ruleset import target_ruleset_id


LIVE_CHECK_MAX_AGE = timedelta(seconds=45)
LIVE_PROGRESS_MAX_AGE = timedelta(minutes=2)
ARCHIVE_PROGRESS_MAX_AGE = timedelta(minutes=30)
HISTORY_PROGRESS_MAX_AGE = timedelta(minutes=30)
PHASE_PRIORITY = ("failed", "delayed", "updating", "awaiting_source", "pending", "current")


@dataclass(frozen=True)
class Freshness:
    phase: str
    reason: str
    watermark: str | int | None
    target: str | int | None
    last_verified_at: datetime | None
    last_checked_at: datetime | None


@dataclass(frozen=True)
class HistoricalCorrectionsStatus:
    pending: int
    failed: int
    awaiting_source: int
    processed: int
    cursor: date | None
    started_at: datetime | None
    updated_at: datetime | None
    verified_on: date | None
    retry_at: datetime | None
    scan_failed: bool


@dataclass(frozen=True)
class DatabaseCatchupStatus:
    phase: str
    live_phase: str
    archive_phase: str
    live_completed: int
    live_total: int
    archive_completed: int
    archive_total: int
    live: Freshness
    daily_archive: Freshness
    history: Freshness
    historical_corrections: HistoricalCorrectionsStatus | None


def database_catchup_status(
    *, now: datetime, cursor: int | None, target: int | None,
    start: int | None, checked_at: datetime | None,
    cursor_updated_at: datetime | None, archive_started_at: datetime | None,
    archive_updated_at: datetime | None, archive_processed: int, archive_total: int,
    covered_through: date | None = None, archive_verified_at: datetime | None = None,
    missing_day: date | None = None, archive_attempt_phase: str | None = None,
    archive_attempt_at: datetime | None = None,
    active_ruleset: str | None = None, target_ruleset: str | None = None,
    promoted_at: datetime | None = None, replay_status: str | None = None,
    replay_updated_at: datetime | None = None, automation_paused: bool = False,
    historical_corrections: HistoricalCorrectionsStatus | None = None,
    live_target_regressed: bool = False, replay_pause_reason: str | None = None,
) -> DatabaseCatchupStatus:
    if live_target_regressed:
        live_phase, live_reason = "delayed", "The live source returned an older target"
    elif target is None or checked_at is None:
        live_phase, live_reason = "delayed", "No live source target has been verified"
    elif cursor is None or cursor < target:
        if cursor_updated_at is not None and now - cursor_updated_at > LIVE_PROGRESS_MAX_AGE:
            live_phase, live_reason = "delayed", "Live feed cursor stopped advancing"
        else:
            live_phase, live_reason = "updating", "Checking feed entries up to the last source target"
    elif now - checked_at > LIVE_CHECK_MAX_AGE:
        live_phase, live_reason = "delayed", "The live source target was checked over 45 seconds ago"
    else:
        live_phase, live_reason = "current", "The verified live source target has been reached"
    live = Freshness(live_phase, live_reason, cursor, target, cursor_updated_at, checked_at)

    required_day = now.date() - timedelta(days=1)
    if missing_day is None and (covered_through is None or covered_through < required_day):
        missing_day = required_day
    if archive_started_at is not None:
        if archive_updated_at is None or now - archive_updated_at > ARCHIVE_PROGRESS_MAX_AGE:
            archive_phase, archive_reason = "delayed", "Archive reconciliation stopped reporting progress"
        else:
            archive_phase, archive_reason = "updating", "Checking complete daily sources"
    elif missing_day is None:
        archive_phase, archive_reason = "current", "Recent complete daily archives have been verified"
    elif archive_attempt_phase == "awaiting_source":
        archive_phase, archive_reason = "awaiting_source", "Neither daily source has published this date"
    elif archive_attempt_phase == "failed":
        archive_phase, archive_reason = "failed", "Daily source verification failed and will be retried"
    else:
        archive_phase, archive_reason = "pending", "Waiting to verify a complete daily archive"
    archive = Freshness(
        archive_phase, archive_reason, covered_through.isoformat() if covered_through else None,
        (missing_day or required_day).isoformat(), archive_verified_at,
        archive_attempt_at or archive_verified_at,
    )

    if active_ruleset is not None and active_ruleset == target_ruleset:
        history_phase, history_reason = "current", "The target history projection is published"
    elif automation_paused:
        history_phase, history_reason = "pending", "Automatic history promotion is paused"
    elif replay_status == "failed":
        history_phase, history_reason = "failed", "The candidate replay failed"
    elif replay_pause_reason and replay_status == "running":
        history_phase, history_reason = "pending", replay_pause_reason
    elif replay_status == "running":
        if replay_updated_at is None or now - replay_updated_at > HISTORY_PROGRESS_MAX_AGE:
            history_phase, history_reason = "delayed", "History replay stopped reporting checkpoints"
        else:
            history_phase, history_reason = "updating", "Replaying residency checkpoints"
    elif replay_status == "ready":
        history_phase, history_reason = "pending", "The candidate is waiting for promotion"
    else:
        history_phase, history_reason = "pending", "The target residency projection is waiting for replay"
    history = Freshness(history_phase, history_reason, active_ruleset, target_ruleset,
                        promoted_at, replay_updated_at)

    phases = {live_phase, archive_phase, history_phase}
    phase = next(candidate for candidate in PHASE_PRIORITY if candidate in phases)
    first = start if start is not None else cursor if cursor is not None else target
    live_total = max(0, (target or 0) - (first or 0))
    live_completed = max(0, min(live_total, (cursor or 0) - (first or 0)))
    return DatabaseCatchupStatus(
        phase, live_phase, archive_phase, live_completed, live_total,
        max(0, min(archive_processed, archive_total)), max(0, archive_total),
        live, archive, history, historical_corrections,
    )


def load_database_catchup_status(connection, *, now: datetime | None = None) -> DatabaseCatchupStatus:
    now = now or datetime.now(UTC)
    required_day = now.date() - timedelta(days=1)
    with connection.cursor() as query:
        query.execute("""SELECT last_sequence,target_sequence,pass_start_sequence,
                              target_checked_at,updated_at,target_regressed
                         FROM ingestion_cursors WHERE source_name='r2z2'""")
        live = query.fetchone() or (None, None, None, None, None, False)
        query.execute("""SELECT catchup_started_at,catchup_updated_at,
                                 catchup_processed,catchup_total
                          FROM daily_reconciliation_state WHERE singleton""")
        progress = query.fetchone() or (None, None, 0, 0)
        query.execute("""SELECT day, COALESCE(checked_at, completed_at) FROM archive_import_runs
                          WHERE status='completed' AND day <= %s ORDER BY day DESC LIMIT 1""",
                      (required_day,))
        covered_day, archive_verified_at = query.fetchone() or (None, None)
        query.execute("""
            SELECT expected.day::date, a.attempt_phase, a.last_attempt_at
            FROM generate_series(
                LEAST(%s::date, GREATEST(%s::date - 6,
                    COALESCE((SELECT min(day) FROM archive_import_runs WHERE status='completed'), %s::date))),
                %s::date, '1 day') AS expected(day)
            LEFT JOIN archive_import_runs a ON a.day=expected.day::date
            WHERE a.status IS DISTINCT FROM 'completed'
            ORDER BY expected.day DESC LIMIT 1
        """, (required_day,) * 4)
        missing, attempt_phase, attempted_at = query.fetchone() or (None, None, None)
        active_target = target_ruleset_id(connection)
        query.execute("""SELECT ruleset_id,promoted_at,automation_paused
                          FROM active_history_ruleset WHERE singleton""")
        active_ruleset, promoted_at, paused = query.fetchone() or (None, None, False)
        query.execute("""SELECT status,updated_at,pause_reason FROM historical_replay_runs
                          WHERE ruleset_id=%s""", (active_target,))
        replay_status, replay_updated_at, replay_pause_reason = query.fetchone() or (None, None, None)
        query.execute("""
            SELECT q.pending, q.failed, q.awaiting_source, s.historical_processed,
                   s.historical_cursor, s.historical_started_at, s.historical_updated_at,
                   s.historical_finished_on, s.historical_retry_at, s.historical_scan_failed
            FROM daily_reconciliation_state s CROSS JOIN (
                SELECT count(*) FILTER (WHERE pending_since IS NOT NULL) AS pending,
                       count(*) FILTER (WHERE pending_since IS NOT NULL AND outcome='failed') AS failed,
                       count(*) FILTER (WHERE pending_since IS NOT NULL AND outcome='awaiting_source') AS awaiting_source
                FROM historical_archive_checks
            ) q WHERE s.singleton
        """)
        corrections = query.fetchone()

    return database_catchup_status(
        now=now, cursor=live[0], target=live[1], start=live[2], checked_at=live[3],
        cursor_updated_at=live[4], live_target_regressed=live[5], archive_started_at=progress[0], archive_updated_at=progress[1],
        archive_processed=progress[2], archive_total=progress[3],
        covered_through=covered_day, archive_verified_at=archive_verified_at, missing_day=missing,
        archive_attempt_phase=attempt_phase, archive_attempt_at=attempted_at,
        active_ruleset=active_ruleset, target_ruleset=active_target, promoted_at=promoted_at,
        automation_paused=paused, replay_status=replay_status, replay_updated_at=replay_updated_at,
        replay_pause_reason=replay_pause_reason,
        historical_corrections=HistoricalCorrectionsStatus(*corrections) if corrections else None,
    )
