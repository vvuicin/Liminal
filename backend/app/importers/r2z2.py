"""Sequential R2Z2 ingestion and EVE Ref catch-up coordination.

The source is deliberately consumed in sequence order.  Payloads are passed to
the same J-space-only normalizer used for EVE Ref, so the two feeds overlap
safely at the `(killmail_id, occurred_at)` database constraint.
"""
from __future__ import annotations

import gzip
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from psycopg2.extensions import connection as Connection

from app.history.source_revisions import HISTORY_HANDOFF_LOCK_ID, record_source_change
from app.importers.everef import ingest, normalize
from app.observability.metrics import record_ingestion_result

R2Z2_BASE_URL = "https://r2z2.zkillboard.com/ephemeral"
EVE_REF_BASE_URL = "https://data.everef.net/killmails"
DEFAULT_R2Z2_RATE_LIMIT_RETRIES = 20
R2Z2_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS = 60
R2Z2_SOURCE_MAX_REQUESTS_PER_SECOND = 15.0
DEFAULT_R2Z2_REQUESTS_PER_SECOND = 10.0
R2Z2_POLL_LOCK_ID = 673_913_109
R2Z2_USER_AGENT = "Liminal/0.1 (+https://github.com/victorvuicin/liminal)"
logger = logging.getLogger(__name__)


class R2Z2RateLimitError(RuntimeError):
    """Raised after the R2Z2 live feed remains rate limited."""


def r2z2_rate_limit_retry_limit() -> int:
    try:
        return max(0, int(os.getenv("R2Z2_RATE_LIMIT_RETRY_LIMIT", str(DEFAULT_R2Z2_RATE_LIMIT_RETRIES))))
    except ValueError:
        return DEFAULT_R2Z2_RATE_LIMIT_RETRIES


def r2z2_requests_per_second() -> float:
    """Return a safe client-side ceiling below R2Z2's documented maximum."""
    try:
        configured = float(os.getenv("R2Z2_REQUESTS_PER_SECOND", str(DEFAULT_R2Z2_REQUESTS_PER_SECOND)))
    except ValueError:
        configured = DEFAULT_R2Z2_REQUESTS_PER_SECOND
    return min(R2Z2_SOURCE_MAX_REQUESTS_PER_SECOND, max(0.1, configured))


@dataclass
class R2Z2RequestPacer:
    """Space requests so a catch-up replay cannot exceed the source limit."""

    requests_per_second: float
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    last_request_at: float | None = None

    def wait(self) -> None:
        minimum_interval = 1 / self.requests_per_second
        now = self.clock()
        if self.last_request_at is not None:
            delay = minimum_interval - (now - self.last_request_at)
            if delay > 0:
                self.sleep(delay)
        self.last_request_at = self.clock()


def _rate_limit_delay(error: HTTPError, retry_index: int) -> float:
    retry_after = error.headers.get("Retry-After") if error.headers else None
    try:
        delay = float(retry_after)
    except (TypeError, ValueError):
        delay = 0.0
    if delay > 0:
        return delay
    return float(min(2**retry_index, R2Z2_RATE_LIMIT_MAX_FALLBACK_DELAY_SECONDS))


def archive_url(day: date) -> str:
    return f"{EVE_REF_BASE_URL}/{day.year}/killmails-{day.isoformat()}.tar.bz2"


def _get_json(
    url: str,
    *,
    transport: Callable = urlopen,
    sleep: Callable[[float], None] = time.sleep,
    retry_limit: int | None = None,
    pacer: R2Z2RequestPacer | None = None,
) -> dict[str, Any]:
    if retry_limit is None:
        retry_limit = r2z2_rate_limit_retry_limit()
    request = Request(url, headers={"User-Agent": R2Z2_USER_AGENT, "Accept-Encoding": "gzip"})
    for attempt in range(retry_limit + 1):
        try:
            if pacer is not None:
                pacer.wait()
            with transport(request, timeout=30) as response:
                payload = response.read()
                content_encoding = response.headers.get("Content-Encoding", "").lower()
                if "gzip" in content_encoding:
                    payload = gzip.decompress(payload)
                return json.loads(payload)
        except HTTPError as error:
            if error.code != 429 or attempt == retry_limit:
                if error.code == 429:
                    raise R2Z2RateLimitError(url) from error
                raise
            delay = _rate_limit_delay(error, attempt + 1)
            logger.warning(
                "R2Z2 rate limited live-feed request; retrying in %.1f seconds (%s/%s)",
                delay,
                attempt + 1,
                retry_limit,
            )
            sleep(delay)
    raise RuntimeError("unreachable")


def fetch_sequence(get_json: Callable[[str], dict[str, Any]] = _get_json) -> int:
    sequence = get_json(f"{R2Z2_BASE_URL}/sequence.json").get("sequence")
    if type(sequence) is not int or sequence < 0:
        raise ValueError("R2Z2 sequence response did not contain a non-negative integer")
    return sequence


def unwrap_event(envelope: dict[str, Any]) -> dict[str, Any]:
    """Convert R2Z2's envelope to the archive/ESI-shaped killmail payload."""
    payload = envelope.get("esi")
    if not isinstance(payload, dict):
        raise TypeError("R2Z2 event did not contain an esi killmail payload")
    result = dict(payload)
    zkb = envelope.get("zkb")
    if isinstance(zkb, dict) and isinstance(zkb.get("totalValue"), (int, float)):
        result["zkb"] = {"totalValue": zkb["totalValue"]}
    # R2Z2 calls this field `hash`, whereas EVE Ref supplies `killmail_hash`.
    result["killmail_hash"] = str(result.get("killmail_hash") or envelope.get("hash") or "")
    if not result["killmail_hash"]:
        raise ValueError("R2Z2 event did not contain a killmail hash")
    return result


def _cursor(connection: Connection) -> int | None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT last_sequence FROM ingestion_cursors WHERE source_name = 'r2z2'")
        row = cursor.fetchone()
    return None if row is None else row[0]


def _record_cursor(connection: Connection, sequence: int) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO ingestion_cursors(source_name,last_sequence,updated_at)
               VALUES ('r2z2',%s,now())
               ON CONFLICT(source_name) DO UPDATE SET last_sequence=EXCLUDED.last_sequence, updated_at=EXCLUDED.updated_at""",
            (sequence,),
        )
    connection.commit()


def _record_target(connection: Connection, sequence: int) -> int:
    """Persist the checked source ceiling before consuming its events."""
    with connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO ingestion_cursors
               (source_name,last_sequence,target_sequence,pass_start_sequence,target_checked_at)
               VALUES ('r2z2',%s,%s,%s,now())
               ON CONFLICT(source_name) DO UPDATE SET
                 pass_start_sequence=CASE
                   WHEN ingestion_cursors.target_sequence IS NULL
                     OR ingestion_cursors.last_sequence>=ingestion_cursors.target_sequence
                   THEN ingestion_cursors.last_sequence
                   ELSE ingestion_cursors.pass_start_sequence END,
                 updated_at=CASE
                   WHEN ingestion_cursors.target_sequence IS NULL
                     OR ingestion_cursors.last_sequence>=ingestion_cursors.target_sequence
                   THEN now() ELSE ingestion_cursors.updated_at END,
                 target_regressed=EXCLUDED.target_sequence <
                   GREATEST(ingestion_cursors.target_sequence,ingestion_cursors.last_sequence),
                 target_sequence=GREATEST(EXCLUDED.target_sequence,ingestion_cursors.target_sequence,
                                          ingestion_cursors.last_sequence),
                 target_checked_at=CASE WHEN EXCLUDED.target_sequence >=
                   GREATEST(ingestion_cursors.target_sequence,ingestion_cursors.last_sequence)
                   THEN EXCLUDED.target_checked_at ELSE ingestion_cursors.target_checked_at END
               RETURNING target_sequence""",
            (sequence - 1, sequence, sequence - 1),
        )
        target = cursor.fetchone()[0]
    connection.commit()
    return target


def poll_once(
    connection: Connection,
    jspace_ids: set[int],
    *,
    get_json: Callable[[str], dict[str, Any]] | None = None,
) -> int:
    """Consume all currently available events once and return J-space events seen."""
    if get_json is None:
        pacer = R2Z2RequestPacer(r2z2_requests_per_second())

        def get_json(url: str) -> dict[str, Any]:
            return _get_json(url, pacer=pacer)
    try:
        return _poll_once(connection, jspace_ids, get_json=get_json)
    except R2Z2RateLimitError as error:
        logger.warning("R2Z2 remains rate limited; skipping this live poll: %s", error)
        return 0


def _poll_once(
    connection: Connection,
    jspace_ids: set[int],
    *,
    get_json: Callable[[str], dict[str, Any]],
) -> int:
    latest = fetch_sequence(get_json)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", (R2Z2_POLL_LOCK_ID,))
        acquired = cursor.fetchone()[0]
    connection.commit()
    if not acquired:
        return 0
    try:
        previous = _cursor(connection)
        start = latest if previous is None else previous + 1
        latest = _record_target(connection, latest)
        return _consume_sequences(connection, jspace_ids, start, latest, get_json)
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", (R2Z2_POLL_LOCK_ID,))
        connection.commit()


def _consume_sequences(connection, jspace_ids, start, latest, get_json):
    accepted = 0
    for sequence in range(start, latest + 1):
        try:
            envelope = get_json(f"{R2Z2_BASE_URL}/{sequence}.json")
        except HTTPError as error:
            if error.code == 404:
                logger.info("R2Z2 sequence %s has not been published; preserving the cursor", sequence)
                return accepted
            raise
        event = normalize(unwrap_event(envelope), jspace_ids)
        if event:
            ingest(connection, [event], f"{R2Z2_BASE_URL}/{sequence}.json",
                   source_name="r2z2", commit=False)
            with connection.cursor() as cursor:
                cursor.execute(
                    """WITH first_live_observation AS (
                           UPDATE killmails SET live_observed=TRUE
                           WHERE killmail_id=%s AND occurred_at=%s AND
                             COALESCE(live_observed, source_name='r2z2') IS FALSE
                           RETURNING solar_system_id, (occurred_at AT TIME ZONE 'UTC')::date AS day
                       )
                       INSERT INTO data_coverage_daily(solar_system_id,day,r2z2_count)
                       SELECT solar_system_id,day,1 FROM first_live_observation
                       ON CONFLICT(solar_system_id,day) DO UPDATE SET
                           r2z2_count=data_coverage_daily.r2z2_count + 1""",
                    (event.killmail_id, event.occurred_at),
                )
            accepted += 1
        else:
            record_ingestion_result(
                connection,
                source_name="r2z2",
                seen=1,
                rejected=1,
            )
        # Advance even for k-space events: they are intentionally out of scope,
        # not failures to be replayed forever.
        _record_cursor(connection, sequence)
    return accepted


def missing_archive_days(connection: Connection, *, today: date, lookback_days: int = 7) -> list[date]:
    """Find every complete UTC day not yet verified by an EVE Ref archive.

    Archive catch-up is the authoritative gap healer.  It must not depend on a
    prior R2Z2 observation: an outage can leave no live coverage row at all.
    """
    first = today - timedelta(days=lookback_days)
    last = today - timedelta(days=1)
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT days.day::date
               FROM generate_series(%s::date, %s::date, interval '1 day') AS days(day)
               LEFT JOIN archive_import_runs AS runs
                 ON runs.day = days.day::date AND runs.status = 'completed'
               WHERE runs.day IS NULL
               ORDER BY days.day""",
            (first, last),
        )
        return [row[0] for row in cursor.fetchall()]


def mark_archive_completed(connection: Connection, day: date, source_url: str, *,
                           coverage_source: str = "everef", source_total: int | None = None,
                           index_digest: str | None = None, commit: bool = True) -> None:
    if coverage_source not in ("everef", "zkill_history"):
        raise ValueError("unknown coverage source")
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute("SELECT status,coverage_source,source_total,index_digest FROM archive_import_runs WHERE day=%s", (day,))
        previous = cursor.fetchone()
        cursor.execute(
            """INSERT INTO archive_import_runs
                 (day,source_url,status,completed_at,coverage_source,source_total,index_digest,checked_at,last_attempt_at)
               VALUES (%s,%s,'completed',now(),%s,%s,%s,now(),clock_timestamp())
               ON CONFLICT(day) DO UPDATE SET source_url=EXCLUDED.source_url,
                 status='completed',completed_at=EXCLUDED.completed_at,error=NULL,
                 coverage_source=EXCLUDED.coverage_source,source_total=EXCLUDED.source_total,
                 index_digest=EXCLUDED.index_digest,checked_at=EXCLUDED.checked_at,
                 last_attempt_at=EXCLUDED.last_attempt_at,attempt_phase=NULL""",
            (day, source_url, coverage_source, source_total, index_digest),
        )
        reconcile_archive_coverage(connection, days=(day,), cursor=cursor)
        if previous != ("completed", coverage_source, source_total, index_digest):
            record_source_change(connection, day, "everef_archive" if coverage_source == "everef" else "zkill_archive")
    if commit:
        connection.commit()


def reconcile_archive_coverage(connection: Connection, *, days: tuple[date, ...] | None = None,
                               cursor: Any | None = None) -> None:
    """Cover all J-systems only after a daily archive was fully reconciled."""
    owns_cursor = cursor is None
    if cursor is None:
        cursor = connection.cursor()
    try:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (HISTORY_HANDOFF_LOCK_ID,))
        cursor.execute(
            """INSERT INTO data_coverage_daily
                 (solar_system_id,day,everef_imported,zkill_reconciled,r2z2_count)
               SELECT system.solar_system_id,runs.day,
                      runs.coverage_source='everef',runs.coverage_source='zkill_history',0
               FROM wormhole_systems AS system CROSS JOIN archive_import_runs AS runs
               WHERE runs.status='completed' AND (%s::date[] IS NULL OR runs.day=ANY(%s))
               ON CONFLICT(solar_system_id,day) DO UPDATE SET
                 everef_imported=data_coverage_daily.everef_imported OR EXCLUDED.everef_imported,
                 zkill_reconciled=data_coverage_daily.zkill_reconciled OR EXCLUDED.zkill_reconciled""",
            (list(days) if days is not None else None, list(days) if days is not None else None),
        )
    finally:
        if owns_cursor:
            cursor.close()
