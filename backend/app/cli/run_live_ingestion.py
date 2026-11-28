"""Run one R2Z2 poll or the daily 02:00 UTC EVE Ref catch-up."""
from __future__ import annotations

import argparse
import logging
import os
import tarfile
import time
from collections.abc import Callable
from contextlib import closing, nullcontext
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg2

from app.activity.aggregates import adjacent_structure_days, aggregate_day
from app.history.materialize import materialize_history_as_of
from app.history.prune import prune_history_window
from app.history.ruleset_pointer import resolve_ruleset_id
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID
from app.history.window import archive_window_start, public_history_cutoff
from app.importers.everef import ArchiveStats, ingest, iter_archive
from app.importers.r2z2 import (
    archive_url,
    mark_archive_completed,
    poll_once,
)
from app.observability.metrics import (
    finish_ingestion_job,
    record_ingestion_result,
    start_ingestion_job,
)

logger = logging.getLogger(__name__)
DEFAULT_EVE_REF_RATE_LIMIT_RETRIES = 20
EVE_REF_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS = 60


def refresh_pending_live_aggregates(db: object, *, commit: bool = True) -> None:
    """Materialize changed UTC combat days, including interrupted earlier polls."""
    # Hold the same lock as source writers until the aggregate revisions commit:
    # an event committed during aggregation must remain pending for the next poll.
    with (db if commit else nullcontext()), db.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cutoff = public_history_cutoff(db)
        cursor.execute(
            """SELECT combat.day FROM source_fact_revisions AS combat
               LEFT JOIN source_fact_revisions AS daily
                 ON daily.day=combat.day AND daily.kind='daily_aggregates'
               WHERE combat.kind='combat' AND combat.day >= %s
                 AND (daily.revision IS NULL OR combat.revision > daily.revision)
               ORDER BY combat.day""",
            (cutoff,),
        )
        changed = {day for (day,) in cursor.fetchall()}
        dependent = {related for day in changed for related in adjacent_structure_days(db, day, cutoff=cutoff)}
        for day in sorted(changed | dependent):
            aggregate_day(db, day, commit=False)


def refresh_history_after_archive_catchup(db: object, *, as_of: date) -> None:
    """Advance departure state only after a completed EVE Ref reconciliation."""
    if materialize_history_as_of(db, as_of=as_of).frozen:
        return
    cutoff = archive_window_start(db)
    prune_history_window(db, cutoff, resolve_ruleset_id(db, None))


def eve_ref_rate_limit_retry_limit() -> int:
    try:
        return max(0, int(os.getenv("EVE_REF_RATE_LIMIT_RETRY_LIMIT", str(DEFAULT_EVE_REF_RATE_LIMIT_RETRIES))))
    except ValueError:
        return DEFAULT_EVE_REF_RATE_LIMIT_RETRIES


def _rate_limit_delay(error: HTTPError, retry_index: int) -> float:
    retry_after = error.headers.get("Retry-After") if error.headers else None
    try:
        delay = float(retry_after)
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(retry_after)
            if retry_at.tzinfo is not None:
                return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
        delay = -1.0
    if 0 <= delay < float("inf"):
        return delay
    return float(min(2**retry_index, EVE_REF_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS))


def open_archive_with_rate_limit_retry(
    url: str,
    *,
    method: str = "GET",
    timeout: int = 120,
    retry_limit: int | None = None,
    transport: Callable = urlopen,
    sleep: Callable[[float], None] = time.sleep,
    compressed: bool = False,
):
    """Open an EVE Ref archive, pausing only for temporary rate limits."""
    if retry_limit is None:
        retry_limit = eve_ref_rate_limit_retry_limit()
    headers = {"User-Agent": "Liminal/0.1 (+https://github.com/vvuicin/Liminal)"}
    if compressed:
        headers["Accept-Encoding"] = "gzip"
    request = Request(url, headers=headers, method=method)
    for attempt in range(retry_limit + 1):
        try:
            return transport(request, timeout=timeout)
        except HTTPError as error:
            if error.code != 429 or attempt == retry_limit:
                raise
            delay = _rate_limit_delay(error, attempt + 1)
            logger.warning(
                "EVE Ref rate limited archive request; retrying in %.1f seconds (%s/%s)",
                delay,
                attempt + 1,
                retry_limit,
            )
            sleep(delay)
    raise RuntimeError("unreachable")


class InvalidEveRefArchive(ValueError):
    """The downloaded daily archive could not be decoded or verified."""


class DailyArchiveUnpublished(HTTPError):
    """Both complete daily sources report that this date is unavailable."""


def import_day(
    db: object, jspace_ids: set[int], day: date, *,
    totals: dict | Callable[[], dict] | None = None, commit: bool = True,
    request_retry_limit: int | None = None, prefer_zkill: bool = False,
) -> int:
    from app.importers.r2z2 import _get_json
    from app.importers.zkill_history import history_totals, reconstruct_day

    open_archive = open_archive_with_rate_limit_retry
    get_json = None
    if request_retry_limit is not None:
        open_archive = partial(open_archive, retry_limit=request_retry_limit, timeout=30)
        get_json = partial(_get_json, retry_limit=request_retry_limit)
    url = archive_url(day)
    stats = ArchiveStats()
    try:
        if prefer_zkill:
            observed = totals() if callable(totals) else totals
            key = day.strftime("%Y%m%d")
            if observed is None or key not in observed:
                raise ValueError("Historical source observation is missing")
            return reconstruct_day(db, jspace_ids, day, total=observed[key],
                                   open_raw=open_archive, get_json=get_json, commit=commit)
        try:
            with open_archive(url) as response:
                try:
                    events = list(iter_archive(response, jspace_ids, stats, expected_day=day))
                except (ValueError, OSError, EOFError, tarfile.TarError, IncompleteRead) as error:
                    raise InvalidEveRefArchive(f"Invalid EVE Ref archive for {day}: {error}") from error
        except (HTTPError, URLError, TimeoutError, InvalidEveRefArchive) as error:
            if isinstance(error, HTTPError) and error.code not in (404,410,500,502,503,504):
                raise
            logger.warning("Could not verify EVE Ref for %s (%s). Checking zKillboard history.", day, error)
            available = totals() if callable(totals) else totals
            if available is None:
                available = history_totals()
            key = day.strftime('%Y%m%d')
            if key not in available:
                if isinstance(error, HTTPError) and error.code in (404, 410):
                    raise DailyArchiveUnpublished(url, 404, "No published daily history from either source",
                                                  {}, None) from error
                raise
            # A previously verified fallback with the same append-only total
            # needs no second raw download after another EVE Ref 404.
            with db.cursor() as cursor:
                cursor.execute("""SELECT source_total FROM archive_import_runs
                    WHERE day=%s AND status='completed' AND coverage_source='zkill_history'""", (day,))
                prior = cursor.fetchone()
                if prior and prior[0] == available[key]:
                    cursor.execute('''UPDATE archive_import_runs SET checked_at=now(),error=NULL,
                                       last_attempt_at=clock_timestamp(),attempt_phase=NULL WHERE day=%s''', (day,))
                    if commit:
                        db.commit()
                    return 0
            try:
                return reconstruct_day(db, jspace_ids, day, total=available[key],
                                       open_raw=open_archive, get_json=get_json, commit=commit)
            except HTTPError as fallback_error:
                if isinstance(error, InvalidEveRefArchive) and fallback_error.code in {404, 410}:
                    raise error from fallback_error
                raise
        count = ingest(db, events, url, commit=False)
        record_ingestion_result(db, source_name="everef", seen=stats.rejected, rejected=stats.rejected)
        mark_archive_completed(db, day, url, source_total=count + stats.rejected, commit=commit)
        return count
    except Exception as error:
        db.rollback()
        with db.cursor() as cursor:
            cursor.execute(
                """INSERT INTO archive_import_runs(day,source_url,status,error,last_attempt_at,attempt_phase)
                   VALUES (%s,%s,'failed',%s,clock_timestamp(),%s) ON CONFLICT(day)
                   DO UPDATE SET status=CASE WHEN archive_import_runs.status='completed' THEN 'completed' ELSE 'failed' END,
                     error=EXCLUDED.error,last_attempt_at=EXCLUDED.last_attempt_at,attempt_phase=EXCLUDED.attempt_phase""",
                (day, url, str(error)[:1000],
                 "awaiting_source" if isinstance(error, DailyArchiveUnpublished) else "failed"),
            )
        db.commit()
        raise


def import_available_catchup_days(db: object, jspace_ids: set[int], days: list[date]) -> None:
    """Continue past absent daily archives while preserving their uncovered status."""
    for day in days:
        try:
            count = import_day(db, jspace_ids, day)
        except HTTPError as error:
            if error.code != 404:
                raise
            logger.warning("EVE Ref archive absent for %s; continuing catch-up", day)
            continue
        print(f"Imported {count} J-space EVE Ref events for {day}.")
        aggregate_day(db, day)


def main() -> None:
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("live", "catchup"))
    parser.add_argument("--lookback-days", type=int, default=90)
    parser.add_argument("--scope", choices=("full", "recent", "historical"), default="full")
    args = parser.parse_args()
    name = "live" if args.mode == "live" else f"archive_{args.scope}"
    retry = 6 if args.mode == "live" else 60 if args.scope == "historical" else 600
    with closing(psycopg2.connect(os.environ["DATABASE_URL"])) as db:
        start_ingestion_job(db, name)
        try:
            with db.cursor() as cursor:
                cursor.execute("SELECT solar_system_id FROM wormhole_systems")
                jspace_ids = {row[0] for row in cursor}
            if args.mode == "live":
                accepted = poll_once(db, jspace_ids)
                refresh_pending_live_aggregates(db)
                with db.cursor() as cursor:
                    cursor.execute("""
                        SELECT c.last_sequence >= c.target_sequence AND NOT c.target_regressed
                               AND c.target_checked_at >= h.started_at
                        FROM ingestion_cursors c CROSS JOIN ingestion_job_health h
                        WHERE c.source_name='r2z2' AND h.job_name='live'
                    """)
                    checked = cursor.fetchone()
                complete = bool(checked and checked[0])
                print(f"Processed {accepted} J-space R2Z2 events.")
            else:
                from app.history.daily_coverage import reconcile_completed_days

                complete = reconcile_completed_days(db, jspace_ids, lookback_days=args.lookback_days,
                                                    scope=args.scope)
        except Exception as error:
            db.rollback()
            finish_ingestion_job(db, name, phase="failed", retry_seconds=retry,
                                 failure_kind=type(error).__name__)
            raise
        finish_ingestion_job(db, name, phase="current" if complete else "waiting",
                             retry_seconds=retry if not complete else None)
        if args.mode == "catchup" and args.scope == "full" and not complete:
            raise SystemExit("Full archive reconciliation was incomplete")


if __name__ == "__main__":
    main()
