"""Reconcile retained public days and persist restart-safe catch-up progress."""

from __future__ import annotations

import json
import logging
import tarfile
from datetime import UTC, date, datetime, timedelta
from functools import partial
from urllib.error import HTTPError, URLError

from app.activity.aggregates import adjacent_structure_days, aggregate_day
from app.history.historical_corrections import BATCH_DAYS, BATCH_SECONDS, reconcile_historical
from app.history.window import public_history_cutoff
from app.importers.r2z2 import _get_json, reconcile_archive_coverage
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


def _contiguous_through(db, first: date, target: date) -> date:
    with db.cursor() as q:
        q.execute("""
            SELECT COALESCE(min(expected.day)::date - 1, %s::date)
            FROM generate_series(%s::date, %s::date, '1 day') AS expected(day)
            LEFT JOIN archive_import_runs a ON a.day=expected.day::date
            WHERE a.status IS DISTINCT FROM 'completed'
        """, (target, first, target))
        return q.fetchone()[0]


def _recent_repair(db, jspace_ids: set[int], today: date, lookback_days: int) -> bool:
    from app.cli.run_live_ingestion import (
        DailyArchiveUnpublished, import_day, refresh_history_after_archive_catchup,
    )

    target = today - timedelta(days=1)
    cutoff = public_history_cutoff(db)
    with db.cursor() as q:
        q.execute("""
            SELECT completed_through, history_refresh_required,
                   (SELECT max(r.selected_days[cardinality(r.selected_days)])
                    FROM historical_replay_runs r WHERE status='promoted')
            FROM daily_reconciliation_state WHERE singleton
        """)
        previous, refresh_required, foundation_end = q.fetchone()
        anchor = previous or foundation_end
        first = anchor + timedelta(days=1) if anchor else today - timedelta(days=lookback_days)
        if cutoff != date(1970, 1, 1) and anchor is not None:
            first = max(first, cutoff)
        q.execute("""
            SELECT expected.day::date FROM generate_series(%s::date,%s::date,'1 day') AS expected(day)
            LEFT JOIN archive_import_runs a ON a.day = expected.day::date
            WHERE a.status IS DISTINCT FROM 'completed' ORDER BY expected.day DESC
        """, (first, target))
        days = [row[0] for row in q.fetchall()]
        q.execute("""UPDATE daily_reconciliation_state SET
            catchup_started_at=CASE WHEN %s > 0 THEN clock_timestamp() ELSE NULL END,
            catchup_updated_at=clock_timestamp(), catchup_total=%s, catchup_processed=0
            WHERE singleton""", (len(days), len(days)))
    db.commit()

    totals = None
    totals_error = None

    def source_totals():
        nonlocal totals, totals_error
        if totals is None and totals_error is None:
            try:
                totals = history_totals()
            except (URLError, TimeoutError, ValueError) as error:
                totals_error = error
        if totals_error is not None:
            raise totals_error
        return totals

    try:
        for processed, day in enumerate(days, 1):
            try:
                count = import_day(db, jspace_ids, day, totals=source_totals, commit=False)
            except DailyArchiveUnpublished:
                logger.info("Complete daily sources have not published %s", day)
                _record_catchup_progress(db, processed)
                continue
            except (URLError, TimeoutError, ValueError, OSError, EOFError, tarfile.TarError) as error:
                logger.warning("Could not verify %s; the next pass will retry it: %s", day, error)
                _record_catchup_progress(db, processed)
                if isinstance(error, HTTPError) and error.code in (401, 403, 429):
                    break
                continue
            for affected in sorted({day} | adjacent_structure_days(db, day, cutoff=cutoff)):
                aggregate_day(db, affected, commit=False)
            through = _contiguous_through(db, first, target)
            with db.cursor() as q:
                q.execute("""UPDATE daily_reconciliation_state SET
                    completed_through=%s, retry_required=TRUE, history_refresh_required=TRUE,
                    catchup_processed=%s, catchup_updated_at=clock_timestamp()
                    WHERE singleton""", (through, processed))
            db.commit()
            refresh_required = True
            logger.info("Verified %s (%s J-space events)", day, count)
        through = _contiguous_through(db, first, target)
        if refresh_required:
            refresh_history_after_archive_catchup(db, as_of=today)
        with db.cursor() as q:
            q.execute("""UPDATE daily_reconciliation_state SET
                completed_through=%s, retry_required=%s, history_refresh_required=FALSE,
                catchup_started_at=NULL, catchup_updated_at=clock_timestamp(),
                last_success_at=CASE WHEN %s THEN clock_timestamp() ELSE last_success_at END
                WHERE singleton""", (through, through < target, through >= target))
        db.commit()
        return through >= target
    except Exception:
        db.rollback()
        with db.cursor() as q:
            q.execute("""UPDATE daily_reconciliation_state SET
                retry_required=TRUE, catchup_started_at=NULL, catchup_updated_at=clock_timestamp()
                WHERE singleton""")
        db.commit()
        raise


def reconcile_completed_days(
    db, jspace_ids: set[int], *, today: date | None = None,
    lookback_days: int = 90, scope: str = "full",
    batch_days: int = BATCH_DAYS, budget_seconds: int = BATCH_SECONDS,
) -> bool:
    from app.cli.run_live_ingestion import (
        import_day,
        refresh_history_after_archive_catchup,
    )

    today = today or datetime.now(UTC).date()
    if min(lookback_days, batch_days, budget_seconds) < 1:
        raise ValueError("Reconciliation limits must be positive")
    if scope not in ("full", "recent", "historical"):
        raise ValueError(f"Unknown reconciliation scope: {scope}")
    with db.cursor() as q:
        q.execute("SELECT pg_try_advisory_lock(%s)", (CATCHUP_LOCK_ID,))
        acquired = q.fetchone()[0]
    db.commit()
    if not acquired:
        raise RuntimeError("Daily reconciliation is already running")
    try:
        if scope == "recent":
            return _recent_repair(db, jspace_ids, today, lookback_days)
        if scope == "historical":
            return reconcile_historical(
                db, jspace_ids, today=today, lookback_days=lookback_days,
                batch_days=batch_days, budget_seconds=budget_seconds,
                fetch_totals=lambda: history_totals(get_json=partial(_get_json, retry_limit=0)),
            )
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
                count = import_day(db, jspace_ids, day, totals=totals)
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
                EOFError,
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
