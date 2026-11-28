"""Read-only, source-backed database catch-up status for the browser."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


LIVE_CHECK_MAX_AGE = timedelta(seconds=45)
LIVE_PROGRESS_MAX_AGE = timedelta(minutes=2)
ARCHIVE_PROGRESS_MAX_AGE = timedelta(minutes=30)


@dataclass(frozen=True)
class DatabaseCatchupStatus:
    phase: str
    live_phase: str
    archive_phase: str
    live_completed: int = 0
    live_total: int = 0
    archive_completed: int = 0
    archive_total: int = 0


def database_catchup_status(
    *, now: datetime, cursor: int | None, target: int | None,
    start: int | None, checked_at: datetime | None,
    cursor_updated_at: datetime | None, archive_started_at: datetime | None,
    archive_updated_at: datetime | None, archive_processed: int,
    archive_total: int,
) -> DatabaseCatchupStatus:
    if target is None or checked_at is None:
        live_phase = "delayed"
    elif cursor is None or cursor < target:
        live_phase = (
            "delayed" if cursor_updated_at is not None
            and now - cursor_updated_at > LIVE_PROGRESS_MAX_AGE else "updating"
        )
    elif now - checked_at > LIVE_CHECK_MAX_AGE:
        live_phase = "delayed"
    else:
        live_phase = "current"

    if archive_started_at is None:
        archive_phase = "current"
    elif archive_updated_at is None or now - archive_updated_at > ARCHIVE_PROGRESS_MAX_AGE:
        archive_phase = "delayed"
    else:
        archive_phase = "updating"

    if live_phase != "current":
        phase = live_phase
    else:
        phase = archive_phase
    first = start if start is not None else (cursor if cursor is not None else target)
    live_total = max(0, (target or 0) - (first or 0))
    live_completed = max(0, min(live_total, (cursor or 0) - (first or 0)))
    return DatabaseCatchupStatus(
        phase, live_phase, archive_phase, live_completed, live_total,
        max(0, min(archive_processed, archive_total)), max(0, archive_total),
    )


def load_database_catchup_status(connection) -> DatabaseCatchupStatus:
    with connection.cursor() as cursor:
        cursor.execute("""SELECT last_sequence,target_sequence,pass_start_sequence,
                              target_checked_at,updated_at
                       FROM ingestion_cursors WHERE source_name='r2z2'""")
        live = cursor.fetchone()
        cursor.execute("""SELECT catchup_started_at,catchup_updated_at,
                              catchup_processed,catchup_total
                       FROM daily_reconciliation_state WHERE singleton""")
        archive = cursor.fetchone()
    return database_catchup_status(
        now=datetime.now(UTC),
        cursor=live[0] if live else None,
        target=live[1] if live else None,
        start=live[2] if live else None,
        checked_at=live[3] if live else None,
        cursor_updated_at=live[4] if live else None,
        archive_started_at=archive[0] if archive else None,
        archive_updated_at=archive[1] if archive else None,
        archive_processed=archive[2] if archive else 0,
        archive_total=archive[3] if archive else 0,
    )
