"""Run one R2Z2 poll or the daily 02:00 UTC EVE Ref catch-up."""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psycopg2

from app.activity.aggregates import aggregate_day
from app.importers.everef import ArchiveStats, ingest, iter_archive
from app.importers.r2z2 import (
    archive_url,
    mark_archive_completed,
    missing_archive_days,
    poll_once,
    reconcile_archive_coverage,
)
from app.observability.metrics import record_ingestion_result

logger = logging.getLogger(__name__)
DEFAULT_EVE_REF_RATE_LIMIT_RETRIES = 20
EVE_REF_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS = 60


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
    timeout: int = 120,
    retry_limit: int | None = None,
    transport: Callable = urlopen,
    sleep: Callable[[float], None] = time.sleep,
):
    """Open an EVE Ref archive, pausing only for temporary rate limits."""
    if retry_limit is None:
        retry_limit = eve_ref_rate_limit_retry_limit()
    request = Request(url, headers={"User-Agent": "Liminal/0.1"})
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
        if accepted:
            aggregate_day(db, datetime.now(UTC).date())
        print(f"Processed {accepted} J-space R2Z2 events.")
        return
    today = datetime.now(UTC).date()
    # Repair coverage rows created before coverage was made source-based.
    reconcile_archive_coverage(db)
    db.commit()
    days = missing_archive_days(db, today=today, lookback_days=args.lookback_days)
    for day in days:
        print(f"Imported {import_day(db, jspace_ids, day)} J-space EVE Ref events for {day}.")
        aggregate_day(db, day)


if __name__ == "__main__":
    main()
