"""Validate daily zKillboard history before it supplies public-day coverage."""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from itertools import chain
from typing import BinaryIO

import ijson

from app.importers.everef import NormalizedKillmail, ingest, normalize
from app.importers.r2z2 import _get_json, mark_archive_completed
from app.observability.metrics import record_ingestion_result

HISTORY_BASE_URL = "https://r2z2.zkillboard.com/history"


@dataclass(frozen=True)
class ValidatedDailyHistory:
    events: list[NormalizedKillmail]
    source_total: int
    index_digest: str


def history_totals(*, get_json: Callable | None = None) -> dict[str, int]:
    totals = (get_json or _get_json)(f"{HISTORY_BASE_URL}/totals.json")
    if not isinstance(totals, dict) or any(
        not re.fullmatch(r"\d{8}", key) or type(value) is not int or value < 0
        for key, value in totals.items()
    ):
        raise ValueError("Invalid zKillboard history totals")
    return totals


def parse_daily_history(
    stream: BinaryIO, *, index: dict, total: int, day: date, jspace_ids: set[int]
) -> ValidatedDailyHistory:
    if (
        not isinstance(index, dict)
        or type(total) is not int
        or total < 0
        or len(index) != total
        or any(
            not isinstance(key, str)
            or not key.isdigit()
            or int(key) <= 0
            or not isinstance(value, str)
            or not re.fullmatch(r"[0-9a-fA-F]{40}", value)
            for key, value in index.items()
        )
    ):
        raise ValueError("zKillboard index does not match its advertised total")
    seen = set()
    events = []
    try:
        parsed = ijson.parse(stream, use_float=True)
        first = next(parsed)
        if first != ("", "start_map", None):
            raise ValueError(
                "zKillboard raw history must be an object keyed by kill ID"
            )
        for key, payload in ijson.kvitems(chain([first], parsed), ""):
            if key in seen or key not in index or not isinstance(payload, dict):
                raise ValueError("Unexpected or duplicate zKillboard kill ID")
            seen.add(key)
            stamp = datetime.fromisoformat(payload["killmail_time"])
            if (
                type(payload["killmail_id"]) is not int
                or payload["killmail_id"] != int(key)
                or stamp.tzinfo is None
                or stamp.astimezone(UTC).date() != day
                or payload.get("killmail_hash", index[key]) != index[key]
            ):
                raise ValueError("zKillboard history ID, hash or UTC date mismatch")
            payload["killmail_hash"] = index[key]
            event = normalize(payload, jspace_ids)
            if event:
                events.append(replace(event, occurred_at=stamp.astimezone(UTC)))
    except (
        ijson.JSONError,
        AttributeError,
        StopIteration,
        KeyError,
        TypeError,
        OverflowError,
    ) as error:
        raise ValueError("Malformed or truncated zKillboard daily history") from error
    if seen != index.keys():
        raise ValueError("zKillboard raw history is incomplete relative to its index")
    digest = hashlib.sha256(
        json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return ValidatedDailyHistory(events, total, digest)


def reconstruct_day(
    db,
    jspace_ids: set[int],
    day: date,
    *,
    total: int,
    open_raw: Callable,
    get_json: Callable | None = None,
    commit: bool = True,
) -> int:
    if day >= datetime.now(UTC).date():
        raise ValueError("Only completed UTC days can be reconciled")
    index = (get_json or _get_json)(f"{HISTORY_BASE_URL}/{day:%Y%m%d}.json")
    url = f"{HISTORY_BASE_URL}/raw/{day:%Y%m%d}.json"
    # Fully parse/validate before ingest: no partial file can mark a day covered.
    with open_raw(url, compressed=True) as response:
        stream = (
            gzip.GzipFile(fileobj=response)
            if response.headers.get("Content-Encoding", "").lower() == "gzip"
            else response
        )
        result = parse_daily_history(
            stream, index=index, total=total, day=day, jspace_ids=jspace_ids
        )
    count = ingest(db, result.events, url, source_name="zkill_history", commit=False)
    record_ingestion_result(
        db, source_name="zkill_history", seen=total - count, rejected=total - count
    )
    mark_archive_completed(
        db,
        day,
        url,
        coverage_source="zkill_history",
        source_total=total,
        index_digest=result.index_digest,
        commit=commit,
    )
    return count
