"""Run one R2Z2 poll or the daily 02:00 UTC EVE Ref catch-up."""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from urllib.error import HTTPError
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
    missing_archive_days,
    poll_once,
    reconcile_archive_coverage,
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
    prune_history_window(db, cutoff, resolve_ruleset_id(db))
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
):
    """Open an EVE Ref archive, pausing only for temporary rate limits."""
    if retry_limit is None:
        retry_limit = eve_ref_rate_limit_retry_limit()
    request = Request(url, headers={"User-Agent": "Liminal/0.1"}, method=method)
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


def import_day(db: object, jspace_ids: set[int], day: date) -> int:
    url = archive_url(day)
    stats = ArchiveStats()
    try:
        with open_archive_with_rate_limit_retry(url) as response:
            count = ingest(db, iter_archive(response, jspace_ids, stats), url)
        record_ingestion_result(
            db,
            source_name="everef",
            seen=stats.rejected,
            rejected=stats.rejected,
        )
        db.commit()
        mark_archive_completed(db, day, url)
        return count
    except Exception as error:
        with db.cursor() as cursor:
            cursor.execute(
                """INSERT INTO archive_import_runs(day,source_url,status,error)
                   VALUES (%s,%s,'failed',%s) ON CONFLICT(day)
                   DO UPDATE SET status='failed', error=EXCLUDED.error""",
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
    # Repair coverage rows created before coverage was made source-based.
    reconcile_archive_coverage(db)
    db.commit()
    days = missing_archive_days(db, today=today, lookback_days=args.lookback_days)
    import_available_catchup_days(db, jspace_ids, days)
    # R2Z2 live polls intentionally do not call this: only a completed archive
    # reconciliation can supply the full-day absence coverage required by history.
    refresh_history_after_archive_catchup(db, as_of=today - timedelta(days=1))


if __name__ == "__main__":
    main()
