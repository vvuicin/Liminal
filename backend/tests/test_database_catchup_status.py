from datetime import UTC, datetime, timedelta

from app.setup.catchup_status import database_catchup_status


NOW = datetime(2026, 11, 28, 0, 0, tzinfo=UTC)


def test_live_backlog_uses_persisted_source_target_and_start() -> None:
    status = database_catchup_status(
        now=NOW, cursor=150, target=200, start=100, checked_at=NOW,
        cursor_updated_at=NOW, archive_started_at=None,
        archive_updated_at=None, archive_processed=0, archive_total=0,
    )
    assert status.phase == "updating"
    assert status.live_phase == "updating"
    assert (status.live_completed, status.live_total) == (50, 100)


def test_stale_source_cannot_claim_live_is_current() -> None:
    status = database_catchup_status(
        now=NOW, cursor=200, target=200, start=100,
        checked_at=NOW - timedelta(minutes=2), cursor_updated_at=NOW,
        archive_started_at=None, archive_updated_at=None,
        archive_processed=0, archive_total=0,
    )
    assert status.live_phase == "delayed"
    assert status.phase == "delayed"


def test_long_backlog_keeps_progress_while_cursor_advances() -> None:
    status = database_catchup_status(
        now=NOW, cursor=150, target=200, start=100,
        checked_at=NOW - timedelta(minutes=10), cursor_updated_at=NOW,
        archive_started_at=None, archive_updated_at=None,
        archive_processed=0, archive_total=0,
    )
    assert status.live_phase == "updating"
    assert (status.live_completed, status.live_total) == (50, 100)


def test_new_source_target_extends_progress_without_claiming_current() -> None:
    status = database_catchup_status(
        now=NOW, cursor=200, target=210, start=100,
        checked_at=NOW, cursor_updated_at=NOW,
        archive_started_at=None, archive_updated_at=None,
        archive_processed=0, archive_total=0,
    )
    assert status.live_phase == "updating"
    assert (status.live_completed, status.live_total) == (100, 110)


def test_archive_job_progress_is_separate_from_live_events() -> None:
    status = database_catchup_status(
        now=NOW, cursor=200, target=200, start=100, checked_at=NOW,
        cursor_updated_at=NOW, archive_started_at=NOW,
        archive_updated_at=NOW, archive_processed=2, archive_total=7,
    )
    assert status.phase == "updating"
    assert status.live_phase == "current"
    assert (status.archive_completed, status.archive_total) == (2, 7)


def test_stale_archive_job_is_delayed_and_completed_job_is_hidden() -> None:
    values = dict(
        now=NOW, cursor=200, target=200, start=100, checked_at=NOW,
        cursor_updated_at=NOW, archive_updated_at=NOW - timedelta(hours=1),
        archive_processed=2, archive_total=7,
    )
    assert database_catchup_status(**values, archive_started_at=NOW - timedelta(hours=2)).phase == "delayed"
    assert database_catchup_status(**values, archive_started_at=None).phase == "current"
