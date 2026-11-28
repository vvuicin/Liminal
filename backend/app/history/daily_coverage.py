"""Reconcile retained public days and persist restart-safe catch-up progress."""

from __future__ import annotations

import json
import logging
import tarfile
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError, URLError

from app.activity.aggregates import aggregate_day
from app.history.window import public_history_cutoff
from app.importers.r2z2 import reconcile_archive_coverage
from app.importers.zkill_history import history_totals

logger = logging.getLogger(__name__)
CATCHUP_LOCK_ID = 673_913_108


def _record_catchup_progress(db, processed: int) -> None:
    with db.cursor() as q:
        q.execute("""UPDATE daily_reconciliation_state SET
            catchup_processed=%s,catchup_updated_at=clock_timestamp()
            WHERE singleton""", (processed,))
    db.commit()


def reconciliation_days(
    *, first: date, today: date, completed: dict, totals: dict, previous_totals: dict,
    scope: str = "full", completed_through: date | None = None,
) -> list[date]:
    if scope not in ("full", "recent", "historical"):
        raise ValueError(f"Unknown reconciliation scope: {scope}")
    days = []
    for offset in range((today - first).days):
        day = first + timedelta(days=offset)
        row = completed.get(day)
        if scope == "recent":
            if (completed_through is None or day > completed_through) and row is None:
                days.append(day)
            continue
        if scope == "historical" and (
            completed_through is None or day > completed_through
            or (today - day).days <= 7
        ):
            continue
        key = day.strftime("%Y%m%d")
        changed = (
            key in previous_totals
            and key in totals
            and previous_totals[key] != totals[key]
        )
        checked = row and row["checked_at"] and row["checked_at"].date() == today
        if (
            row is None
            or changed
            or bool(row and row.get("error"))
            or (
                not checked
                and (
                    row["coverage_source"] == "zkill_history"
                    or (today - day).days <= 7
                )
            )
        ):
            days.append(day)
    # Put missing recent days ahead of older corrections. EVE Ref's archived
    # count and zKillboard's current count are different source snapshots;
    # their mismatch alone does not establish a changed day.
    days.reverse()
    return days


def reconcile_completed_days(
    db, jspace_ids: set[int], *, today: date | None = None,
    lookback_days: int = 90, scope: str = "full",
) -> bool:
    from app.cli.run_live_ingestion import (
        import_day,
        refresh_history_after_archive_catchup,
    )

    today = today or datetime.now(UTC).date()
    if lookback_days < 1:
        raise ValueError("lookback_days must be positive")
    if scope not in ("full", "recent", "historical"):
        raise ValueError(f"Unknown reconciliation scope: {scope}")
    with db.cursor() as q:
        q.execute("SELECT pg_try_advisory_lock(%s)", (CATCHUP_LOCK_ID,))
        acquired = q.fetchone()[0]
    db.commit()
    if not acquired:
        raise RuntimeError("Daily reconciliation is already running")
    try:
        if scope == "historical":
            with db.cursor() as q:
                q.execute("""UPDATE daily_reconciliation_state
                    SET historical_checked_on=%s WHERE singleton""", (today,))
            db.commit()
        cutoff = public_history_cutoff(db)
        first = (
            today - timedelta(days=lookback_days)
            if cutoff == date(1970, 1, 1)
            else min(cutoff, today - timedelta(days=lookback_days))
        )
        # One totals request per catch-up, then only changed/missing daily files.
        retryable_errors = []
        try:
            totals = history_totals()
        except (HTTPError, URLError, TimeoutError, ValueError) as error:
            logger.warning(
                "zKillboard totals unavailable; continuing EVE Ref reconciliation: %s",
                error,
            )
            totals = None
            retryable_errors.append(str(error))
        with db.cursor() as q:
            q.execute(
                "SELECT source_totals,completed_through FROM daily_reconciliation_state WHERE singleton"
            )
            previous, completed_through = q.fetchone()
            q.execute(
                """SELECT day,coverage_source,source_total,checked_at,error FROM archive_import_runs
                WHERE status='completed' AND day BETWEEN %s AND %s""",
                (first, today - timedelta(days=1)),
            )
            completed = {
                day: {
                    "coverage_source": source,
                    "source_total": total,
                    "checked_at": checked,
                    "error": error,
                }
                for day, source, total, checked, error in q.fetchall()
            }
        reconcile_archive_coverage(db)
        db.commit()
        days = reconciliation_days(
            first=first,
            today=today,
            completed=completed,
            totals=totals or {},
            previous_totals=previous,
            scope=scope,
            completed_through=completed_through,
        )
        with db.cursor() as q:
            q.execute("""UPDATE daily_reconciliation_state SET
                catchup_started_at=CASE WHEN %s > 0 THEN clock_timestamp() ELSE NULL END,
                catchup_updated_at=clock_timestamp(),catchup_total=%s,catchup_processed=0
                WHERE singleton""", (len(days), len(days)))
        db.commit()
        imported_any = False
        for processed, day in enumerate(days, start=1):
            try:
                count = import_day(db, jspace_ids, day, totals=totals or {})
            except HTTPError as error:
                if error.code == 429 or error.code in (400, 401, 403):
                    raise
                if error.code not in (404, 410):
                    retryable_errors.append(f"{day}: {error}")
                logger.warning(
                    "Daily history unavailable for %s; keeping previous coverage and continuing: %s",
                    day,
                    error,
                )
                _record_catchup_progress(db, processed)
                continue
            except (
                URLError,
                TimeoutError,
                ValueError,
                OSError,
                tarfile.TarError,
            ) as error:
                db.rollback()
                retryable_errors.append(f"{day}: {error}")
                logger.warning(
                    "Daily history invalid/unavailable for %s; continuing later days: %s",
                    day,
                    error,
                )
                _record_catchup_progress(db, processed)
                continue
            imported_any = True
            aggregate_day(db, day)
            logger.info(
                "Reconciled %s (%s J-space events; duplicates are retained once)",
                day,
                count,
            )
            _record_catchup_progress(db, processed)
        # A still-unpublished day adds no evidence; do not rematerialize history
        # on every retry while waiting for either complete daily source.
        if imported_any:
            refresh_history_after_archive_catchup(db, as_of=today)
        with db.cursor() as q:
            if scope == "historical":
                retained = {
                    key: total for key, total in (totals or {}).items()
                    if first <= datetime.strptime(key, "%Y%m%d").date() < today
                } if totals is not None else previous
                q.execute("""UPDATE daily_reconciliation_state SET
                    source_totals=%s::jsonb,
                    historical_finished_on=%s,
                    catchup_started_at=NULL,catchup_updated_at=clock_timestamp()
                    WHERE singleton""", (json.dumps(retained),
                                           today if not retryable_errors else None))
                db.commit()
                return not retryable_errors
            q.execute(
                "SELECT EXISTS(SELECT 1 FROM archive_import_runs WHERE day=%s AND status='completed')",
                (today - timedelta(days=1),),
            )
            ready = q.fetchone()[0]
            retained = {
                key: total
                for key, total in (totals or {}).items()
                if first <= datetime.strptime(key, "%Y%m%d").date() < today
            }
            if totals is None or scope == "recent":
                retained = previous
            successful = ready and not retryable_errors
            q.execute(
                """UPDATE daily_reconciliation_state SET source_totals=%s::jsonb,
                retry_required=%s,
                catchup_started_at=NULL,catchup_updated_at=clock_timestamp(),
                completed_through=CASE WHEN %s THEN %s ELSE completed_through END,
                last_success_at=CASE WHEN %s THEN clock_timestamp() ELSE last_success_at END
                WHERE singleton""",
                (
                    json.dumps(retained),
                    not successful,
                    ready,
                    today - timedelta(days=1),
                    successful,
                ),
            )
        db.commit()
        return successful
    finally:
        db.rollback()
        with db.cursor() as q:
            q.execute("SELECT pg_advisory_unlock(%s)", (CATCHUP_LOCK_ID,))
        db.commit()


def available_daily_history_days(
    end: date, count: int, excluded=()
) -> tuple[date, ...]:
    from app.history.everef_index import available_archive_days

    if count < 1:
        raise ValueError("archive count must be positive")
    found = set()
    try:
        found.update(
            datetime.strptime(key, "%Y%m%d").date() for key in history_totals()
        )
    except (HTTPError, URLError, TimeoutError):
        logger.warning(
            "zKillboard history index unavailable; selecting EVE Ref archives"
        )
    try:
        found.update(available_archive_days(end, count, excluded))
    except (HTTPError, URLError, TimeoutError, RuntimeError):
        if not found:
            raise
        logger.warning(
            "EVE Ref archive index unavailable; selecting zKillboard history"
        )
    selected = sorted(day for day in found if day <= end and day not in excluded)[
        -count:
    ]
    if len(selected) != count:
        raise RuntimeError(f"Fewer than {count} completed daily archives are available")
    return tuple(selected)
