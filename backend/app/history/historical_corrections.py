"""Scan older archive observations and apply them in restartable daily batches."""

import logging
import tarfile
from datetime import UTC, datetime, timedelta
from random import uniform
from time import monotonic
from urllib.error import HTTPError, URLError

from psycopg2.extras import execute_values

from app.activity.aggregates import adjacent_structure_days, aggregate_day
from app.history.window import public_history_cutoff
from app.importers.r2z2 import R2Z2RateLimitError

logger = logging.getLogger(__name__)
RECENT_DAYS = 7
BATCH_DAYS = 5
BATCH_SECONDS = 120
SOURCE_FAILURES = (URLError, TimeoutError, ValueError, OSError, EOFError, tarfile.TarError)


def _recent_current(db, target):
    with db.cursor() as query:
        query.execute("""SELECT completed_through >= %s AND NOT retry_required
                         FROM daily_reconciliation_state WHERE singleton""", (target,))
        return bool(query.fetchone()[0])


def _scan(db, *, today, first, last, fetch_totals):
    from app.cli.run_live_ingestion import _rate_limit_delay

    try:
        totals = fetch_totals()
    except (*SOURCE_FAILURES, R2Z2RateLimitError) as error:
        logger.warning("Historical source totals check failed: %s", error)
        retry = 600 + uniform(0, 60)
        response = error.__cause__ if isinstance(error, R2Z2RateLimitError) else error
        if isinstance(response, HTTPError) and response.code == 429:
            retry = max(retry, _rate_limit_delay(response, 1))
        with db.cursor() as query:
            query.execute("""UPDATE daily_reconciliation_state SET historical_scan_failed=TRUE,
                historical_retry_at=clock_timestamp() + %s * INTERVAL '1 second',
                historical_updated_at=clock_timestamp() WHERE singleton""", (retry,))
        db.commit()
        return False
    with db.cursor() as query:
        query.execute("SELECT source_totals FROM daily_reconciliation_state WHERE singleton")
        legacy = query.fetchone()[0]
        query.execute("""
            SELECT d.day::date, a.status, a.coverage_source, a.error, a.source_total,
                   q.day IS NOT NULL, q.observed_total, q.applied_total, q.pending_since
            FROM generate_series(%s::date,%s::date,'1 day') d(day)
            LEFT JOIN archive_import_runs a ON a.day=d.day::date
            LEFT JOIN historical_archive_checks q ON q.day=d.day::date
        """, (first, last))
        observed = []
        for day, status, source, archive_error, source_total, tracked, old_total, applied, pending in query:
            key = f"{day:%Y%m%d}"
            if not tracked:
                old_total = source_total if status == "completed" and source == "zkill_history" else legacy.get(key)
                applied = old_total if status == "completed" else None
            fresh_total = totals.get(key, old_total)
            needs_check = (
                pending is not None or status != "completed" or source == "zkill_history"
                or (not tracked and archive_error is not None)
                or (fresh_total is not None and fresh_total != applied)
            )
            observed.append((day, fresh_total, applied, needs_check))
        if observed:
            execute_values(query, """
                INSERT INTO historical_archive_checks(day,observed_total,applied_total,observed_at,
                                                     pending_since,next_attempt_at)
                SELECT v.day,v.observed,v.applied,clock_timestamp(),
                       CASE WHEN v.due THEN clock_timestamp() END,
                       CASE WHEN v.due THEN clock_timestamp() END
                FROM (VALUES %s) v(day,observed,applied,due)
                ON CONFLICT (day) DO UPDATE SET
                  observed_total=EXCLUDED.observed_total, observed_at=EXCLUDED.observed_at,
                  outcome=CASE
                    WHEN EXCLUDED.observed_total IS DISTINCT FROM historical_archive_checks.observed_total
                      AND EXCLUDED.pending_since IS NOT NULL THEN NULL
                    ELSE historical_archive_checks.outcome END,
                  pending_since=COALESCE(historical_archive_checks.pending_since,EXCLUDED.pending_since),
                  next_attempt_at=CASE
                    WHEN EXCLUDED.observed_total IS DISTINCT FROM historical_archive_checks.observed_total
                      AND EXCLUDED.pending_since IS NOT NULL THEN clock_timestamp()
                    ELSE COALESCE(historical_archive_checks.next_attempt_at,EXCLUDED.next_attempt_at) END
            """, observed, template="(%s::date,%s::integer,%s::integer,%s::boolean)")
        query.execute("""UPDATE daily_reconciliation_state
            SET historical_checked_on=%s,historical_retry_at=NULL,historical_scan_failed=FALSE,
                historical_updated_at=clock_timestamp()
            WHERE singleton""", (today,))
    db.commit()
    return True


def _record_result(db, *, day, outcome, processed, retry_seconds=None):
    with db.cursor() as query:
        query.execute("""
            UPDATE historical_archive_checks SET checked_at=clock_timestamp(),
                outcome=%s, pending_since=CASE WHEN %s IS NULL THEN NULL ELSE pending_since END,
                next_attempt_at=clock_timestamp() + %s * INTERVAL '1 second',
                attempts=CASE WHEN %s IS NULL THEN 0 ELSE attempts+1 END,
                applied_total=CASE WHEN %s IS NULL THEN observed_total ELSE applied_total END
            WHERE day=%s
        """, (outcome, retry_seconds, retry_seconds, retry_seconds, retry_seconds, day))
        query.execute("""UPDATE daily_reconciliation_state SET historical_processed=%s,
             historical_cursor=%s, historical_updated_at=clock_timestamp(),
             history_refresh_required=history_refresh_required OR %s
             WHERE singleton""", (processed, day, outcome == "verified"))
    db.commit()


def reconcile_historical(db, systems, *, today, lookback_days, batch_days, budget_seconds, fetch_totals):
    from app.cli.run_live_ingestion import (
        DailyArchiveUnpublished, _rate_limit_delay, import_day, refresh_history_after_archive_catchup,
    )
    deadline = monotonic() + budget_seconds
    target = today - timedelta(days=1)
    if not _recent_current(db, target):
        return False
    cutoff = public_history_cutoff(db)
    first = cutoff if cutoff.year != 1970 else today - timedelta(days=lookback_days)
    last = today - timedelta(days=RECENT_DAYS + 1)
    with db.cursor() as query:
        query.execute("""SELECT historical_checked_on < %s OR historical_checked_on IS NULL,
                          historical_retry_at IS NULL OR historical_retry_at <= clock_timestamp()
                         FROM daily_reconciliation_state WHERE singleton""", (today,))
        needs_scan, can_scan = query.fetchone()
        query.execute("""DELETE FROM historical_archive_checks WHERE day < %s""", (first,))
        query.execute("""UPDATE daily_reconciliation_state SET historical_started_at=clock_timestamp(),
                         historical_updated_at=clock_timestamp(),historical_processed=0 WHERE singleton""")
    db.commit()

    try:
        if not can_scan:
            return False
        if needs_scan and not _scan(db, today=today, first=first, last=last, fetch_totals=fetch_totals):
            return False
        with db.cursor() as query:
            query.execute("""
                SELECT day,observed_total,applied_total,attempts FROM historical_archive_checks
                WHERE pending_since IS NOT NULL AND next_attempt_at <= clock_timestamp()
                  AND day BETWEEN %s AND %s ORDER BY day LIMIT %s
            """, (first, last, batch_days))
            dates = query.fetchall()
        db.commit()
        for processed, (day, total, applied, attempts) in enumerate(dates, start=1):
            if monotonic() >= deadline or not _recent_current(db, target):
                break
            db.commit()
            try:
                totals = {f"{day:%Y%m%d}": total} if total is not None else {}
                import_day(db, systems, day, totals=totals, commit=False, request_retry_limit=0,
                           prefer_zkill=total is not None and total != applied)
            except DailyArchiveUnpublished:
                db.rollback()
                _record_result(db, day=day, outcome="awaiting_source", processed=processed,
                               retry_seconds=6 * 3600 + uniform(0, 60))
            except (*SOURCE_FAILURES, R2Z2RateLimitError) as error:
                db.rollback()
                retry_seconds = min(6 * 3600, 600 * 2 ** min(attempts, 6)) + uniform(0, 60)
                response = error.__cause__ if isinstance(error, R2Z2RateLimitError) else error
                if isinstance(response, HTTPError) and response.code == 429:
                    retry_seconds = max(retry_seconds, _rate_limit_delay(response, 1))
                _record_result(db, day=day, outcome="failed", processed=processed,
                               retry_seconds=retry_seconds)
                logger.warning("Historical archive %s will retry: %s", day, error)
                if isinstance(response, HTTPError) and response.code in (401, 403, 429):
                    with db.cursor() as query:
                        query.execute("""UPDATE daily_reconciliation_state
                            SET historical_retry_at=clock_timestamp() + %s * INTERVAL '1 second'
                            WHERE singleton""", (retry_seconds,))
                    db.commit()
                    break
            else:
                for affected in sorted({day} | adjacent_structure_days(db, day, cutoff=first)):
                    aggregate_day(db, affected, commit=False)
                _record_result(db, day=day, outcome="verified", processed=processed)
        with db.cursor() as query:
            query.execute("""SELECT history_refresh_required FROM daily_reconciliation_state WHERE singleton""")
            refresh_needed = query.fetchone()[0]
        if refresh_needed:
            refresh_history_after_archive_catchup(db, as_of=today)
        with db.cursor() as query:
            query.execute("""SELECT NOT EXISTS (
                SELECT 1 FROM historical_archive_checks
                WHERE pending_since IS NOT NULL AND day BETWEEN %s AND %s
                  AND outcome IS DISTINCT FROM 'awaiting_source'
            )""", (first, last))
            finished = query.fetchone()[0]
            query.execute("""UPDATE daily_reconciliation_state
                SET historical_finished_on=CASE WHEN %s THEN %s ELSE
                      CASE WHEN historical_finished_on=%s THEN NULL ELSE historical_finished_on END END,
                    history_refresh_required=FALSE
                WHERE singleton""", (finished, today, today))
        db.commit()
        return finished
    finally:
        db.rollback()
        with db.cursor() as query:
            query.execute("""UPDATE daily_reconciliation_state SET historical_started_at=NULL,
                historical_updated_at=clock_timestamp() WHERE singleton""")
        db.commit()
