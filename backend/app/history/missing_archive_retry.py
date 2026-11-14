"""Poll unavailable archive days without replaying historical materialization."""
from __future__ import annotations

import logging
import time
from datetime import date
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.importers.r2z2 import archive_url

logger = logging.getLogger(__name__)


def archive_is_available(day: date) -> None:
    request = Request(archive_url(day), headers={"User-Agent": "Liminal/0.1"}, method="HEAD")
    with urlopen(request, timeout=30):
        pass


def wait_for_missing_archives(
    connection,
    *,
    start: date,
    end: date,
    check: Callable[[date], None] = archive_is_available,
    sleep: Callable[[float], None] = time.sleep,
    interval_seconds: int = 3600,
) -> None:
    """Return only after all failed archive URLs exist at the source."""
    if interval_seconds < 1:
        raise ValueError("retry interval must be positive")
    while True:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT day FROM archive_import_runs WHERE status='failed'
                     AND day BETWEEN %s AND %s ORDER BY day""", (start, end),
            )
            missing = [row[0] for row in cursor.fetchall()]
        if not missing:
            return
        unavailable = []
        for day in missing:
            try:
                check(day)
            except (HTTPError, URLError, OSError) as error:
                logger.warning("Historical archive %s remains unavailable: %s", day, error)
                unavailable.append(day)
        if not unavailable:
            return
        sleep(interval_seconds)
