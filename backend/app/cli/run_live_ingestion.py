"""Run one R2Z2 poll or the daily 02:00 UTC EVE Ref catch-up."""
from __future__ import annotations

import argparse
import os
from datetime import UTC, date, datetime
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


def import_day(db: object, jspace_ids: set[int], day: date) -> int:
    url = archive_url(day)
    request = Request(url, headers={"User-Agent": "Liminal/0.1"})
    stats = ArchiveStats()
    try:
        with urlopen(request, timeout=120) as response:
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
