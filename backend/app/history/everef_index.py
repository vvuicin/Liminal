"""Select real EVE Ref archive entries instead of assuming consecutive dates."""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Callable, Collection
from urllib.error import HTTPError
from urllib.request import urlopen

from app.cli.run_live_ingestion import open_archive_with_rate_limit_retry
from app.importers.r2z2 import EVE_REF_BASE_URL, archive_url

ARCHIVE_NAME = re.compile(r"killmails-(\d{4}-\d{2}-\d{2})\.tar\.bz2\Z")


def available_archive_days(
    end: date,
    count: int,
    excluded: Collection[date] = (),
    *,
    transport: Callable = urlopen,
) -> tuple[date, ...]:
    """Return the newest ``count`` listed archive dates through ``end``."""
    if count < 1:
        raise ValueError("archive count must be positive")
    found: set[date] = set()
    for year in range(end.year, 2002, -1):
        url = f"{EVE_REF_BASE_URL}/{year}/index.json"
        try:
            with open_archive_with_rate_limit_retry(url, timeout=30, transport=transport) as response:
                payload = json.load(response)
        except HTTPError as error:
            if error.code == 404:
                continue
            raise
        files = payload.get("files") if isinstance(payload, dict) else None
        if not isinstance(files, list):
            raise ValueError(f"EVE Ref archive index has an unexpected format: {url}")
        for entry in files:
            name = entry.get("name") if isinstance(entry, dict) else None
            match = ARCHIVE_NAME.fullmatch(name) if isinstance(name, str) else None
            if match:
                day = date.fromisoformat(match.group(1))
                if day.year == year and day <= end and day not in excluded:
                    found.add(day)
        if len(found) >= count:
            # The directory index can lag behind a newly uploaded file. Probe
            # every unlisted date in the candidate span before choosing the
            # newest count, so a fresh archive is not silently omitted.
            cutoff = sorted(found, reverse=True)[count - 1]
            day = cutoff
            while day <= end:
                if day not in found and day not in excluded:
                    try:
                        with open_archive_with_rate_limit_retry(
                            archive_url(day), method="HEAD", timeout=30,
                            transport=transport,
                        ):
                            found.add(day)
                    except HTTPError as error:
                        if error.code != 404:
                            raise
                day += timedelta(days=1)
            return tuple(sorted(found, reverse=True)[:count][::-1])
    raise RuntimeError(f"EVE Ref lists fewer than {count} available archives through {end}")
