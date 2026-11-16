"""Run one R2Z2 poll or the daily 02:00 UTC EVE Ref catch-up."""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg2

from app.activity.aggregates import aggregate_day
from app.evictions.materialize import refresh_structure_loss_correlations
from app.evictions.materialize_events import refresh_eviction_events
from app.history.materialize import materialize_history_as_of
from app.history.prune import prune_history_window
from app.history.ruleset_pointer import previous_ruleset_id, resolve_ruleset_id
from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID
from app.history.window import archive_window_start, public_history_cutoff
from app.importers.everef import ArchiveStats, ingest, iter_archive
from app.importers.r2z2 import (
    archive_url,
    mark_archive_completed,
    poll_once,
)
from app.observability.metrics import record_ingestion_result
from app.residency.materialize import refresh_corporation_residency_scores

logger = logging.getLogger(__name__)
DEFAULT_EVE_REF_RATE_LIMIT_RETRIES = 20
EVE_REF_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS = 60


def refresh_pending_live_aggregates(db: object) -> None:
    """Materialize changed UTC combat days, including interrupted earlier polls."""
    # Hold the same lock as source writers until the aggregate revisions commit:
    # an event committed during aggregation must remain pending for the next poll.
    with db, db.cursor() as cursor:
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
        for (day,) in cursor.fetchall():
            aggregate_day(db, day, commit=False)


def refresh_history_after_archive_catchup(db: object, *, as_of: date) -> None:
    """Advance departure state only after a completed EVE Ref reconciliation."""
    refresh_corporation_residency_scores(db, as_of=as_of)
    refresh_structure_loss_correlations(db)
    refresh_eviction_events(db)
    materialize_history_as_of(db, as_of=as_of)
    cutoff = archive_window_start(db)
    prune_history_window(db, cutoff, resolve_ruleset_id(db, None))
    previous = previous_ruleset_id(db)
    if previous:
        prune_history_window(db, cutoff, previous)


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
        delay = 0.0
    if delay > 0:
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


def import_day(db: object, jspace_ids: set[int], day: date, *, totals: dict | None = None) -> int:
    from app.importers.zkill_history import history_totals, reconstruct_day
    url = archive_url(day)
    stats = ArchiveStats()
    try:
        try:
            with open_archive_with_rate_limit_retry(url) as response:
                count = ingest(db, iter_archive(response, jspace_ids, stats), url)
        except (HTTPError, URLError, TimeoutError) as error:
            if isinstance(error, HTTPError) and error.code not in (404,410,500,502,503,504):
                raise
            logger.warning("EVE Ref unavailable for %s (%s); checking zKillboard history", day, error)
            available = totals if totals is not None else history_totals()
            key = day.strftime('%Y%m%d')
            if key not in available:
                raise HTTPError(url, 404, "No published daily history from either source", {}, None) from error
            # A previously verified fallback with the same append-only total
            # needs no second raw download after another EVE Ref 404.
            with db.cursor() as cursor:
                cursor.execute("""SELECT source_total FROM archive_import_runs
                    WHERE day=%s AND status='completed' AND coverage_source='zkill_history'""", (day,))
                prior = cursor.fetchone()
                if prior and prior[0] == available[key]:
                    cursor.execute('UPDATE archive_import_runs SET checked_at=now(),error=NULL WHERE day=%s',(day,))
                    db.commit()
                    return 0
            return reconstruct_day(db, jspace_ids, day, total=available[key],
                                   open_raw=open_archive_with_rate_limit_retry)
        record_ingestion_result(db, source_name="everef", seen=stats.rejected, rejected=stats.rejected)
        db.commit()
        mark_archive_completed(db, day, url, source_total=count+stats.rejected)
        return count
    except Exception as error:
        db.rollback()
        with db.cursor() as cursor:
            cursor.execute(
                """INSERT INTO archive_import_runs(day,source_url,status,error,checked_at)
                   VALUES (%s,%s,'failed',%s,now()) ON CONFLICT(day)
                   DO UPDATE SET status=CASE WHEN archive_import_runs.status='completed' THEN 'completed' ELSE 'failed' END,
                     error=EXCLUDED.error,checked_at=CASE WHEN archive_import_runs.status='completed'
                       THEN archive_import_runs.checked_at ELSE EXCLUDED.checked_at END""",
                (day, url, str(error)[:1000]),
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
    args = parser.parse_args()
    with psycopg2.connect(os.environ["DATABASE_URL"]) as db, db.cursor() as cursor:
        cursor.execute("SELECT solar_system_id FROM wormhole_systems")
        jspace_ids = {row[0] for row in cursor}
    if args.mode == "live":
        accepted = poll_once(db, jspace_ids)
        refresh_pending_live_aggregates(db)
        print(f"Processed {accepted} J-space R2Z2 events.")
        return
    today = datetime.now(UTC).date()
    from app.history.daily_coverage import reconcile_completed_days
    if not reconcile_completed_days(db, jspace_ids, today=today, lookback_days=args.lookback_days):
        raise SystemExit("The latest completed UTC day is not yet available; catch-up will retry")


if __name__ == "__main__":
    main()
