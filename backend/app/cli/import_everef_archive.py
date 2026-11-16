"""Import one EVE Ref daily archive without storing its tarball on disk."""
import argparse
import os
import re
from datetime import date
from urllib.request import Request, urlopen

import psycopg2

from app.importers.everef import ArchiveStats, ingest, iter_archive
from app.importers.r2z2 import mark_archive_completed
from app.observability.metrics import record_ingestion_result

ARCHIVE_DAY_PATTERN = re.compile(r"killmails-(\d{4}-\d{2}-\d{2})\.tar\.bz2$")


def archive_day_from_url(archive_url: str) -> date:
    match = ARCHIVE_DAY_PATTERN.search(archive_url)
    if match is None:
        raise ValueError("archive URL must end with killmails-YYYY-MM-DD.tar.bz2")
    return date.fromisoformat(match.group(1))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive_url")
    args = parser.parse_args()
    archive_day = archive_day_from_url(args.archive_url)
    with psycopg2.connect(os.environ["DATABASE_URL"]) as db, db.cursor() as cursor:
        cursor.execute("SELECT solar_system_id FROM wormhole_systems")
        jspace_ids = {row[0] for row in cursor}
        request = Request(args.archive_url, headers={"User-Agent": "Liminal/0.1"})
        stats = ArchiveStats()
        with urlopen(request, timeout=60) as response:
            count = ingest(db, iter_archive(response, jspace_ids, stats), args.archive_url)
        record_ingestion_result(
            db,
            source_name="everef",
            seen=stats.rejected,
            rejected=stats.rejected,
        )
        db.commit()
        mark_archive_completed(db, archive_day, args.archive_url, source_total=count+stats.rejected)
    print(f"Processed {count} J-space killmails.")


if __name__ == "__main__":
    main()
